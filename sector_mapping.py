"""Reviewed NSE industry hierarchy and sector-index proxies.

The July 2023 taxonomy is never applied before its publication month. Older
direct index proxies preserve the previously reviewed mapping without
retroactively assigning a modern macro/sector hierarchy.
"""
import csv
from datetime import date
from pathlib import Path

ROOT=Path(__file__).resolve().parent
CSV_PATH=ROOT/'sector_mapping.csv'
TAXONOMY='https://www.niftyindices.com/docs/default-source/default-document-library/industry-classification/nse-indices_industry-classification-structure-2023-07.pdf'
INDEX_METHOD='https://www.niftyindices.com/Methodology/Method_NIFTY_Equity_Indices.pdf'
PROXY_EVIDENCE={
 'Nifty Retail':'https://www.niftyindices.com/indices/equity/sectoral-indices/nifty-retail',
 'Nifty Telecommunications':'https://www.niftyindices.com/indices/equity/sectoral-indices/nifty-telecommunications',
 'Nifty Consumer Durables':'https://www.niftyindices.com/indices/equity/sectoral-indices/nifty-consumer-durables-index',
 'Nifty Oil & Gas':'https://www.niftyindices.com/indices/equity/sectoral-indices/nifty-oil-and-gas-index',
}

# Macro, NSE sector, proxy index, source industries. Empty proxy means no
# defensible index in the locally imported price-index store.
GROUPS=[
 ('Commodities','Chemicals','Nifty Chemicals','Chemicals & Petrochemicals|Fertilizers & Agrochemicals'),
 ('Commodities','Construction Materials','','Cement & Cement Products'),
 ('Commodities','Metals & Mining','Nifty Metal','Ferrous Metals|Non - Ferrous Metals|Diversified Metals|Minerals & Mining|Metals & Minerals Trading'),
 ('Consumer Discretionary','Automobile and Auto Components','Nifty Auto','Automobiles|Auto Components'),
 ('Consumer Discretionary','Consumer Durables','Nifty Consumer Durables','Consumer Durables'),
 ('Consumer Discretionary','Consumer Services','Nifty Retail','Retailing'),
 ('Consumer Discretionary','Consumer Services','','Leisure Services|Other Consumer Services'),
 ('Consumer Discretionary','Media, Entertainment & Publication','Nifty Media','Entertainment'),
 ('Consumer Discretionary','Realty','Nifty Realty','Realty'),
 ('Consumer Discretionary','Textiles','','Textiles & Apparels'),
 ('Energy','Oil, Gas & Consumable Fuels','Nifty Oil & Gas','Gas|Oil|Petroleum Products'),
 ('Energy','Oil, Gas & Consumable Fuels','Nifty Energy','Consumable Fuels'),
 ('Fast Moving Consumer Goods','Fast Moving Consumer Goods','Nifty FMCG','Agricultural Food & other Products|Beverages|Cigarettes & Tobacco Products|Food Products|Personal Products|Household Products|Diversified FMCG'),
 ('Financial Services','Financial Services','Nifty Financial Services','Finance|Capital Markets|Insurance|Financial Technology (Fintech)'),
 ('Financial Services','Financial Services','Nifty Bank','Banks'),
 ('Healthcare','Healthcare','Nifty Pharma','Pharmaceuticals & Biotechnology'),
 ('Healthcare','Healthcare','Nifty Healthcare Index','Healthcare Services|Healthcare Equipment & Supplies'),
 ('Industrials','Construction','','Construction'),
 ('Industrials','Capital Goods','','Aerospace & Defense|Agricultural, Commercial & Construction Vehicles|Electrical Equipment|Industrial Manufacturing|Industrial Products'),
 ('Information Technology','Information Technology','Nifty IT','IT - Software|IT - Services'),
 ('Services','Services','','Transport Services|Transport Infrastructure|Commercial Services & Supplies'),
 ('Telecommunication','Telecommunication','Nifty Telecommunications','Telecom - Services|Telecom - Equipment & Accessories'),
 ('Utilities','Power','Nifty Energy','Power'),
 ('Diversified','Diversified','','Diversified'),
]

LEGACY={
 'Banks':'Nifty Bank','IT - Software':'Nifty IT','IT - Services':'Nifty IT',
 'Automobiles':'Nifty Auto','Pharmaceuticals & Biotechnology':'Nifty Pharma',
 'Ferrous Metals':'Nifty Metal','Non - Ferrous Metals':'Nifty Metal','Realty':'Nifty Realty',
}


def rows():
    result=[]
    for industry,index in LEGACY.items():
        result.append(dict(industry=industry,macro_sector='',nse_sector='',sector_index=index,
            effective_from='2020-01-01',mapping_status='legacy_direct_index_proxy',
            evidence_url=TAXONOMY,index_evidence_url=PROXY_EVIDENCE.get(index,INDEX_METHOD)))
    for macro,sector,index,names in GROUPS:
        for industry in names.split('|'):
            result.append(dict(industry=industry,macro_sector=macro,nse_sector=sector,
                sector_index=index,effective_from='2023-07-01',
                mapping_status='official_2023_taxonomy_with_reviewed_index_proxy' if index else 'official_2023_taxonomy_no_index_proxy',
                evidence_url=TAXONOMY,index_evidence_url=PROXY_EVIDENCE.get(index,INDEX_METHOD) if index else ''))
    return result


def write_csv(path=CSV_PATH):
    records=rows()
    with Path(path).open('w',newline='',encoding='utf8') as handle:
        writer=csv.DictWriter(handle,fieldnames=list(records[0]));writer.writeheader();writer.writerows(records)


def load_mapping(on_date,path=CSV_PATH):
    day=str(on_date);selected={}
    with Path(path).open(newline='',encoding='utf8') as handle:
        for row in csv.DictReader(handle):
            if row['effective_from']<=day and (row['industry'] not in selected or row['effective_from']>selected[row['industry']]['effective_from']):
                selected[row['industry']]=row
    return selected


if __name__=='__main__':write_csv()
