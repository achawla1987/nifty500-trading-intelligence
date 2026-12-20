"""Point-in-time NIFTY 500 discovery rankings, independent of strategy tests."""
import argparse
import csv
import json
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import duckdb

from build_indicators import (QUARANTINE_FIELDS, partition_isin_segments,
                              quarantine_null_isin_actions, write_audit_csv)
from factor_engine import calculate_factors, structure_features
from multi_timeframe import weekly_snapshot
from ranking_quality import prepare_stock
from relative_strength import stock_relative_strength
from sector_mapping import load_mapping
from stock_categories import classify

ROOT=Path(__file__).resolve().parent


def _dict_rows(cursor):
    cols=[x[0] for x in cursor.description]
    return [dict(zip(cols,row)) for row in cursor.fetchall()]


def select_isin_segment(rows, active_isin, symbol=None, review_flags=None):
    """Return the latest contiguous exact-ISIN segment matching active_isin.

    NULL-ISIN price bars are never included and never bridged; returns [] if
    active_isin is None.
    """
    segments = partition_isin_segments(rows, symbol=symbol, review_flags=review_flags)
    if not active_isin:
        return []
    matching = [seg_rows for seg_isin, seg_rows in segments if seg_isin == active_isin]
    return matching[-1] if matching else []


def isin_history_bridge(con,isin,symbol,day,review_flags=None):
    """Read earlier symbols where exact ISIN and dated intervals agree.

    Interior NULL-ISIN bars on bridged alias symbols are fetched so they pass
    through partition_isin_segments and trigger the same full reset policy
    instead of being silently dropped in SQL.
    """
    if not isin:return [],[]
    cursor=con.execute("""SELECT p.symbol,p.isin,p.date,p.open,p.high,p.low,p.close,p.volume,d.delivery_pct
        FROM symbol_history h JOIN latest_prices p ON p.symbol=h.symbol AND (p.isin=h.isin OR p.isin IS NULL)
          AND p.date>=h.valid_from AND (h.valid_to IS NULL OR p.date<=h.valid_to)
        LEFT JOIN latest_delivery d ON p.symbol=d.symbol AND p.date=d.date AND p.series=d.series
        WHERE h.isin=? AND h.valid_from<=? AND p.date<=? AND p.series='EQ'
        ORDER BY p.date,p.symbol""",[isin,day,day])
    rows=_dict_rows(cursor)
    if len({r['date'] for r in rows})!=len(rows):return [],[]
    segmented=select_isin_segment(rows,isin,symbol=symbol,review_flags=review_flags)
    aliases=sorted({r['symbol'] for r in segmented})
    if symbol not in aliases or len(aliases)<2:return [],[]
    if not segmented or str(segmented[-1]['date'])!=str(day):return [],[]
    return segmented,aliases


def rank_stocks(on_date,con,cfg,quarantine_log=None,universe_query="membership"):
    day=str(on_date)
    if not con.execute('SELECT 1 FROM latest_prices WHERE date=? LIMIT 1',[day]).fetchone():
        raise ValueError(f'{day} is not an available trading session')
    if universe_query=="all_eq":
        universe=[r[0] for r in con.execute("SELECT DISTINCT symbol FROM latest_prices WHERE series='EQ' AND date<=? ORDER BY symbol",[day]).fetchall()]
    else:
        universe=[r[0] for r in con.execute('SELECT DISTINCT symbol FROM membership WHERE valid_from<=? AND (valid_to IS NULL OR valid_to>?) ORDER BY symbol',[day,day]).fetchall()]
    universe_set=set(universe)
    current=_dict_rows(con.execute("""SELECT p.*,i.* EXCLUDE(symbol,date) FROM latest_prices p
        JOIN indicator_history i ON i.symbol=p.symbol AND i.date=p.date
        WHERE p.date=? AND p.series='EQ'""",[day]))
    current={r['symbol']:r for r in current if r['symbol'] in universe_set}
    history=defaultdict(list)
    if universe_query=="all_eq":
        cursor=con.execute("""SELECT p.symbol,p.isin,p.date,p.open,p.high,p.low,p.close,p.volume,d.delivery_pct
            FROM latest_prices p
            LEFT JOIN latest_delivery d ON d.symbol=p.symbol AND d.date=p.date AND d.series=p.series
            WHERE p.date<=? AND p.series='EQ' ORDER BY p.symbol,p.date""",[day])
    else:
        cursor=con.execute("""SELECT p.symbol,p.isin,p.date,p.open,p.high,p.low,p.close,p.volume,d.delivery_pct
            FROM latest_prices p JOIN (SELECT DISTINCT symbol FROM membership WHERE valid_from<=? AND (valid_to IS NULL OR valid_to>?)) m USING(symbol)
            LEFT JOIN latest_delivery d ON p.symbol=d.symbol AND p.date=d.date AND p.series=d.series
            WHERE p.date<=? AND p.series='EQ' ORDER BY p.symbol,p.date""",[day,day,day])
    cols=[x[0] for x in cursor.description]
    while batch:=cursor.fetchmany(10000):
        for value in batch:
            r=dict(zip(cols,value));history[r['symbol']].append(r)
    actions=defaultdict(list)
    for r in _dict_rows(con.execute("""SELECT symbol,isin,ex_date,type,ratio_num,ratio_den,face_value_from,face_value_to
        FROM latest_actions WHERE ex_date<=? AND type IN ('split','bonus','demerger','merger','rights') ORDER BY symbol,ex_date""",[day])):
        actions[r['symbol']].append(r)
    benchmarks=defaultdict(dict)
    for name,d,close in con.execute('SELECT index_name,date,close FROM market_indices WHERE date<=? ORDER BY index_name,date',[day]).fetchall():
        benchmarks[name][d]=close
    industry={}
    classification_cutoff=date.fromisoformat(day)-timedelta(days=cfg.get('classification_extra_lag_days',5))
    for isin,name,kind,asof,available in con.execute("""SELECT isin,company_name,industry,as_of_date,pit_available_date
        FROM industry_snapshots WHERE as_of_date<=? AND pit_available_date<=?
        QUALIFY row_number() OVER(PARTITION BY isin ORDER BY as_of_date DESC)=1""",[day,str(classification_cutoff)]).fetchall():
        industry[isin]=(name,kind,asof,available)
    mappings=load_mapping(day)
    results=[]
    for symbol in universe:
        r=current.get(symbol)
        if r is None:
            results.append({'date':day,'symbol':symbol,'company_name':None,'sector':None,'industry':None,
                            'overall_score':None,'quality_flags':'missing EQ price or indicator on date',
                            'categories':'','explanation':'unranked: missing current EQ bar or indicator',
                            'unranked_reason':'missing_current_eq_or_indicator'})
            continue
        info=industry.get(r.get('isin'))
        name,source_industry,industry_asof,available=info if info else (None,None,None,None)
        mapping=mappings.get(source_industry,{})
        sector=mapping.get('nse_sector') or None
        macro=mapping.get('macro_sector') or None
        sector_index=mapping.get('sector_index') or None
        unfiltered_raw=history.get(symbol,[])
        active_isin=r.get('isin')
        raw_symbol_actions=actions.get(symbol,[])
        sym_review=[]
        raw=select_isin_segment(unfiltered_raw,active_isin,symbol=symbol,review_flags=sym_review)
        isin_filtered=len(raw)<len(unfiltered_raw)
        history_aliases=[]
        if active_isin and len(raw)<cfg.get('minimum_clean_sessions',253):
            bridge_review=[]
            bridged,aliases=isin_history_bridge(con,active_isin,symbol,day,review_flags=bridge_review)
            if len(bridged)>len(raw):raw=bridged;history_aliases=aliases;sym_review=bridge_review
        raw_actions=([action for alias in history_aliases for action in actions.get(alias,[])]
                     if history_aliases else raw_symbol_actions)
        sym_quarantine=[]
        valid_actions=quarantine_null_isin_actions(raw_actions,symbol=symbol,quarantine_log=sym_quarantine)
        if quarantine_log is not None:quarantine_log.extend(sym_quarantine)
        symbol_actions=[a for a in valid_actions if a.get('isin')==active_isin]
        integrity_flags=[]
        null_bar_count=sum(1 for f in sym_review if f['reason']=='excluded_null_isin_bar')
        if null_bar_count:integrity_flags.append(f'excluded {null_bar_count} NULL-ISIN historical bars; review required')
        if any(f['record_type']=='gap_reset' for f in sym_review):integrity_flags.append('all indicator state reset across NULL-ISIN gap')
        if sym_quarantine:integrity_flags.append(f'quarantined {len(sym_quarantine)} NULL-ISIN corporate actions; review required')
        if history_aliases:recompute_reason='isin_bridge'
        elif isin_filtered and sym_quarantine:recompute_reason='integrity_filter'
        elif sym_quarantine:recompute_reason='action_quarantine'
        elif isin_filtered:recompute_reason='isin_filter'
        else:recompute_reason=None
        bars,usable,quality=prepare_stock(raw,symbol_actions,r,date.fromisoformat(day),
            cfg.get('minimum_clean_sessions',253),cfg.get('minimum_completed_weeks',40),
            force_recompute=bool(recompute_reason),recompute_reason=recompute_reason)
        if not bars or str(bars[-1]['date'])!=day:
            continue
        if usable is None:
            results.append({'date':day,'symbol':symbol,'isin':r.get('isin'),'company_name':name,
                'industry':source_industry,'sector':sector,'macro_sector':macro,
                'sector_index':sector_index,'overall_score':None,'categories':'',
                'last_unresolved_action':str(quality['last_unresolved_action']) if quality['last_unresolved_action'] else None,
                'clean_sessions':quality['clean_sessions'],'clean_complete_weeks':quality['clean_complete_weeks'],
                'history_symbols':' | '.join(history_aliases) if history_aliases else symbol,
                'quality_flags':' | '.join([quality['status'],*integrity_flags]),
                'unranked_reason':quality['status'],
                'explanation':'unranked: '+quality['status']})
            continue
        r=usable
        weekly=weekly_snapshot(bars,bars[-1]['date'])
        features=structure_features(bars,cfg)
        rs=stock_relative_strength(bars,benchmarks,sector_index)
        factors=calculate_factors(r,weekly,rs,features,bars,cfg)
        labels,reasons=classify(r,weekly,rs,features,factors,cfg)
        flags=[]
        if quality['status']=='post_action_recomputed':flags.append('pre-reset unresolved action; clean post-action history used')
        if quality['status']=='isin_bridge_recomputed':flags.append('indicator history recomputed across exact-ISIN dated symbol aliases')
        elif quality['status'] in ('isin_filter_recomputed','action_quarantine_recomputed','integrity_filter_recomputed'):flags.append('indicator history recomputed after ISIN/action filtering')
        flags.extend(integrity_flags)
        if info is None:flags.append('point-in-time industry/name unavailable')
        elif available is not None:flags.append('industry availability uses deadline proxy plus conservative lag, not actual publication timestamp')
        if source_industry and sector_index is None:flags.append('sector index mapping unavailable')
        if factors['missing_components']:flags.append('incomplete factor inputs')
        record={'date':day,'symbol':symbol,'isin':r.get('isin'),'company_name':name,'sector':sector,
                'macro_sector':macro,'industry':source_industry,'basic_industry':None,
                'sector_index':sector_index,'sector_mapping_status':mapping.get('mapping_status'),
                'industry_asof_date':str(industry_asof) if industry_asof else None,
                'industry_available_date':str(available) if available else None,
                'overall_score':factors['overall_score'],
                'last_unresolved_action':str(quality['last_unresolved_action']) if quality['last_unresolved_action'] else None,
                'clean_sessions':quality['clean_sessions'],'clean_complete_weeks':quality['clean_complete_weeks'],
                'history_symbols':' | '.join(history_aliases) if history_aliases else symbol,
                'indicator_basis':quality['status'],
                'daily_trend':factors['daily_trend'],'weekly_trend':weekly.get('weekly_trend'),
                'daily_weekly_alignment':factors['daily_trend'] if factors['daily_trend'] in ('up','down') and factors['daily_trend']==weekly.get('weekly_trend') else None,
                'weekly_completed_date':weekly.get('weekly_date'),'daily_rsi14':r.get('rsi14'),
                'weekly_rsi14':weekly.get('weekly_rsi14'),'relative_volume':r.get('relative_volume'),
                'delivery_pct':r.get('delivery_pct'),'delivery_trend':r.get('delivery_trend'),
                'atr14':r.get('atr14'),'adr20':r.get('adr20'),'bb_width':r.get('bb_width'),
                'nr4':r.get('nr4'),'nr7':r.get('nr7'),
                'volume_expansion':r.get('volume_expansion'),
                'momentum_21d_pct':factors['momentum_21d_pct'],
                'momentum_63d_pct':factors['momentum_63d_pct'],
                'momentum_acceleration_pct':factors['momentum_acceleration_pct'],
                'categories':' | '.join(labels),'explanation':'; '.join(reasons+factors['evidence']),
                'missing_components':' | '.join(factors['missing_components']),
                'score_coverage_pct':factors['score_coverage_pct'],
                'positive_contributors':' | '.join(factors['positive_contributors']),
                'negative_contributors':' | '.join(factors['negative_contributors']),
                'quality_flags':' | '.join(flags),**{f'factor_{k}':v for k,v in factors['factor_scores'].items()},
                **{f'contribution_{k}':v for k,v in factors['factor_contributions'].items()},
                **features,**rs,**{k:v for k,v in weekly.items() if k.startswith('weekly_') and k!='weekly_trend'}}
        results.append(record)
    ranked=sorted((r for r in results if r['overall_score'] is not None),key=lambda r:(-r['overall_score'],r['symbol']))
    for i,r in enumerate(ranked,1):r['overall_rank']=i;r['market_rank']=i
    groups=defaultdict(list)
    for r in ranked:
        if r.get('sector'):groups[r['sector']].append(r)
    for sector,rows in groups.items():
        for i,r in enumerate(rows,1):r['sector_rank']=i
    industries=defaultdict(list)
    for r in ranked:
        if r.get('industry'):industries[r['industry']].append(r)
    for name,rows in industries.items():
        for i,r in enumerate(rows,1):r['industry_rank']=i
    rs_groups=defaultdict(list)
    for r in results:
        if r.get('sector') and r.get('rs_sector_3m') is not None:rs_groups[r['sector']].append(r)
    for sector,rows in rs_groups.items():
        for i,r in enumerate(sorted(rows,key=lambda x:(-x['rs_sector_3m'],x['symbol'])),1):r['sector_rs_rank']=i
    return results


def write_outputs(rows,folder,cfg):
    folder.mkdir(parents=True,exist_ok=True)
    ranked=sorted((r for r in rows if r.get('overall_rank')),key=lambda r:r['overall_rank'])
    groups={'all_stocks':rows,'overall_top20':ranked[:cfg['top_count']],
            'top_by_sector':[r for r in ranked if r.get('sector_rank') and r['sector_rank']<=cfg['sector_top_count']],
            'top_by_industry':[r for r in ranked if r.get('industry_rank') and r['industry_rank']<=cfg['sector_top_count']],
            'top_relative_strength':sorted((r for r in ranked if r.get('rs_nifty500_3m') is not None and r.get('rs_nifty50_3m') is not None),key=lambda r:-r['rs_nifty500_3m'])[:cfg['top_count']],
            'emerging_momentum':[r for r in ranked if 'Emerging Momentum' in r['categories']],
            'breakout_candidates':[r for r in ranked if 'Breakout Candidate' in r['categories']],
            'accumulation_candidates':[r for r in ranked if 'Accumulation Candidate' in r['categories']],
            'weakening_stocks':sorted((r for r in rows if 'Weakening Trend' in r.get('categories','')),
                                     key=lambda r:(r.get('overall_score') is None,r.get('overall_score') or 0,r['symbol']))}
    fields=list(dict.fromkeys(k for r in rows for k in r))
    for name,items in groups.items():
        path=folder/(name+'.csv')
        with path.open('w',newline='',encoding='utf-8') as f:
            writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader();writer.writerows(items)
        src=(path if items else folder/'all_stocks.csv').as_posix().replace("'","''")
        dst=(folder/(name+'.parquet')).as_posix().replace("'","''")
        db=duckdb.connect()
        where='' if items else ' WHERE false'
        db.execute(f"COPY (SELECT * FROM read_csv_auto('{src}',header=true){where}) TO '{dst}' (FORMAT PARQUET,COMPRESSION ZSTD)")
        db.close()
    (folder/'summary.json').write_text(json.dumps({'date':rows[0]['date'] if rows else None,'universe':len(rows),
        'ranked':len(ranked),'industry_available':sum(bool(r.get('industry')) for r in rows),
        'sector_hierarchy_available':sum(bool(r.get('sector')) for r in rows),
        'sector_index_relative_strength_available':sum(r.get('rs_sector_3m') is not None for r in rows),
        'nifty500_relative_strength_available':sum(r.get('rs_nifty500_3m') is not None for r in rows),
        'output_groups':{k:len(v) for k,v in groups.items()}},indent=2))


if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('date',nargs='?');ap.add_argument('--config',type=Path,default=ROOT/'ranking_config.json')
    args=ap.parse_args();cfg=json.loads(args.config.read_text())
    con=duckdb.connect(str(ROOT/'data/nifty500.duckdb'),read_only=True)
    day=args.date or str(con.execute('SELECT max(date) FROM latest_prices').fetchone()[0])
    quarantine_log=[]
    rows=rank_stocks(day,con,cfg,quarantine_log=quarantine_log);con.close()
    folder=ROOT/'data/rankings_phase62'/str(day);write_outputs(rows,folder,cfg)
    write_audit_csv(folder/'quarantined_null_isin_actions.csv',QUARANTINE_FIELDS,quarantine_log)
    print((folder/'summary.json').read_text())
