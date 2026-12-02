"""Generate a fictional A-share-shaped universe, never a market-data file."""


def make_demo_seed():
    industries, stocks = [], []
    sectors = ('科技', '消费', '工业', '医药', '能源', '材料')
    for i in range(24):
        sector = sectors[i % len(sectors)]
        industry_id = f'DEMO-IND-{i:02d}'
        industry_name = f'{sector}演示行业{i + 1:02d}'
        members = []
        for j in range(4):
            ticker = f'SIM{i * 4 + j + 1:04d}.SZ'
            stock = {'ticker': ticker, 'name': f'演示公司{i * 4 + j + 1:02d}',
                     'industry_id': industry_id, 'level1': sector,
                     'level2': f'{sector}演示板块', 'level3': industry_name}
            stocks.append(stock)
            members.append(ticker)
        industries.append({'id': industry_id, 'level1': sector, 'level2': f'{sector}演示板块',
                           'level3': industry_name, 'stockCount': len(members), 'samples': members})
    return {'snapshotDate': None, 'industries': industries, 'stocks': stocks}
