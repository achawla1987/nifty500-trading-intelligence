"""Reproducible Phase 6.2 diagnostics from preserved and revised rankings."""
import csv
from collections import Counter, defaultdict
from pathlib import Path

import duckdb

ROOT=Path(__file__).resolve().parent
DAY='2026-10-30'


def read(path):
    with path.open(newline='',encoding='utf8') as f:return list(csv.DictReader(f))


def write(path,rows):
    fields=list(dict.fromkeys(k for r in rows for k in r))
    with path.open('w',newline='',encoding='utf8') as f:
        writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader();writer.writerows(rows)


def run(day=DAY):
    old={r['symbol']:r for r in read(ROOT/'data/rankings'/day/'all_stocks.csv')}
    new={r['symbol']:r for r in read(ROOT/'data/rankings_phase62'/day/'all_stocks.csv')}
    db=duckdb.connect(str(ROOT/'data/nifty500.duckdb'),read_only=True)
    diagnostics=[]
    for symbol,prior in old.items():
        now=new.get(symbol,{})
        if prior.get('overall_score') and now.get('overall_score'):continue
        series=db.execute('SELECT series,count(*),max(date) FROM latest_prices WHERE symbol=? GROUP BY 1 ORDER BY 1',[symbol]).fetchall()
        dates={s:(n,str(d)) for s,n,d in series}
        bar=db.execute('SELECT series,isin,source FROM latest_prices WHERE symbol=? AND date=? ORDER BY series',[symbol,day]).fetchall()
        indicator=db.execute('SELECT history_count,unresolved_action,ema200 FROM indicator_history WHERE symbol=? AND date=?',[symbol,day]).fetchone()
        events=db.execute("SELECT ex_date,type,raw_subject FROM actions WHERE symbol=? AND ex_date<=? AND type IN ('split','bonus','demerger','merger','rights') ORDER BY ex_date DESC LIMIT 1",[symbol,day]).fetchone()
        symbol_history=db.execute('SELECT count(*) FROM symbol_history WHERE symbol=?',[symbol]).fetchone()[0]
        reason=now.get('unranked_reason') or ('resolved_with_clean_post_action_recalculation' if now.get('overall_score') else 'unresolved')
        diagnostics.append({'symbol':symbol,'baseline_status':'ranked' if prior.get('overall_score') else 'unranked','phase62_status':'ranked' if now.get('overall_score') else 'unranked',
            'phase62_score':now.get('overall_score'),'root_cause':reason,
            'current_price_series':' | '.join(x[0] for x in bar),'current_price_source':' | '.join(x[2] for x in bar),
            'latest_eq_date':dates.get('EQ',(None,None))[1],'latest_be_date':dates.get('BE',(None,None))[1],
            'eq_bar_count':dates.get('EQ',(0,None))[0],'be_bar_count':dates.get('BE',(0,None))[0],
            'missing_current_eq':not any(x[0]=='EQ' for x in bar),
            'missing_current_indicator':indicator is None,'indicator_history_count':indicator[0] if indicator else None,
            'stored_unresolved_action':indicator[1] if indicator else None,'stored_ema200':indicator[2] if indicator else None,
            'latest_action_date':str(events[0]) if events else None,'latest_action_type':events[1] if events else None,
            'latest_action_subject':events[2] if events else None,
            'last_unresolved_action':now.get('last_unresolved_action'),'clean_sessions':now.get('clean_sessions'),
            'clean_complete_weeks':now.get('clean_complete_weeks'),
            'symbol_history_rows':symbol_history,'symbol_mapping_status':'needs_review' if not series and not symbol_history else 'no_evidence_of_mapping_error',
            'benchmark_index_present_on_date':bool(db.execute("SELECT 1 FROM market_indices WHERE index_name='Nifty 500' AND date=? LIMIT 1",[day]).fetchone()),
            'benchmark_3m_relative_strength_calculated':bool(now.get('rs_nifty500_3m')),
            'industry_available':bool(now.get('industry')),
            'sector_index_available':bool(now.get('sector_index')),
            'missing_data_warning':now.get('quality_flags'),
            'resolution_note':'No data synthesized; EQ-only ranking' if not now.get('overall_score') else 'Recomputed stored indicators from clean post-action bars'})
    write(ROOT/'MISSING_STOCK_DIAGNOSTICS.csv',diagnostics)
    maps=read(ROOT/'sector_mapping.csv')
    active={}
    for row in maps:
        if row['effective_from']<=day and (row['industry'] not in active or row['effective_from']>active[row['industry']]['effective_from']):
            active[row['industry']]=row
    by_industry=defaultdict(list)
    for row in new.values():
        if row.get('industry'):by_industry[row['industry']].append(row)
    coverage=[]
    for industry,rows in sorted(by_industry.items()):
        spec=active.get(industry,{})
        index=spec.get('sector_index') or ''
        summary=db.execute('SELECT count(*),min(date),max(date) FROM market_indices WHERE index_name=?',[index]).fetchone() if index else (0,None,None)
        coverage.append({'industry':industry,'macro_sector':spec.get('macro_sector'),'nse_sector':spec.get('nse_sector'),
            'sector_index':index,'mapping_status':spec.get('mapping_status'),'current_stocks':len(rows),
            'current_ranked':sum(bool(r.get('overall_score')) for r in rows),
            'sector_rs_3m_available':sum(bool(r.get('rs_sector_3m')) for r in rows),
            'index_bars_available':summary[0],'index_first_date':str(summary[1]) if summary[1] else None,
            'index_last_date':str(summary[2]) if summary[2] else None})
    write(ROOT/'sector_mapping_coverage.csv',coverage)
    unmapped=[]
    for row in new.values():
        if row.get('sector_index') and row.get('rs_sector_3m'):continue
        reason=('no_dated_industry' if not row.get('industry') else
                'no_reviewed_index_proxy' if not row.get('sector_index') else
                'index_or_stock_lookback_missing')
        unmapped.append({'symbol':row['symbol'],'isin':row.get('isin'),'company_name':row.get('company_name'),
            'industry':row.get('industry'),'sector':row.get('sector'),'sector_index':row.get('sector_index'),
            'reason':reason,'ranked':bool(row.get('overall_score'))})
    write(ROOT/'UNMAPPED_STOCKS.csv',unmapped)
    db.close()
    return {'baseline_unranked':sum(x['baseline_status']=='unranked' for x in diagnostics),
            'recovered':sum(x['baseline_status']=='unranked' and x['phase62_status']=='ranked' for x in diagnostics),
            'newly_excluded':sum(x['baseline_status']=='ranked' and x['phase62_status']=='unranked' for x in diagnostics),
            'current_ranked':sum(bool(x.get('overall_score')) for x in new.values()),
            'sector_index_rs_3m':sum(bool(x.get('rs_sector_3m')) for x in new.values()),
            'unmapped_or_unavailable':len(unmapped)}


if __name__=='__main__':print(run())
