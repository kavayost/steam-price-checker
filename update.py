"""Saves every game's price in every region to data/. GitHub runs this once a day."""
import json, os, re, sys, time, urllib.error, urllib.parse, urllib.request

SHARDS = 500   # must match SHARDS in index.html
BATCH = 1000   # games per request to Steam
PAUSE = 1.6    # seconds between requests, to stay under Steam's limit


def get(url):
    with urllib.request.urlopen(url, timeout=60) as res:
        return json.load(res)


def steam(url):
    """One request to Steam, waiting and retrying when refused. None if it keeps failing."""
    for wait in (30, 120, 300, 300, None):
        time.sleep(PAUSE)
        try:
            return get(url)
        except (OSError, ValueError) as err:
            print('  request failed:', getattr(err, 'code', type(err).__name__), flush=True)
            if wait is None:
                return None
            time.sleep(wait)


def all_games():
    if os.environ.get('APP_IDS'):  # for testing
        return [int(i) for i in os.environ['APP_IDS'].split(',')]
    key = os.environ.get('STEAM_API_KEY')
    if not key:
        sys.exit('STEAM_API_KEY is not set.')
    ids, last = [], 0
    while True:
        query = urllib.parse.urlencode({'key': key, 'max_results': 50000, 'last_appid': last})
        try:
            data = get('https://api.steampowered.com/IStoreService/GetAppList/v1/?' + query)['response']
        except urllib.error.HTTPError as err:  # don't print the address, it holds the key
            sys.exit(f'Could not get the game list: HTTP {err.code}. Check the API key.')
        ids += [app['appid'] for app in data.get('apps', [])]
        if not data.get('have_more_results'):
            return ids
        last = data['last_appid']


def regions():
    """The region list in worker.js, so it is kept in one place."""
    src = open('worker.js', encoding='utf-8').read()
    block = src.split('const REGIONS = {', 1)[1].split('};', 1)[0]
    return dict(re.findall(r"(\w\w): '([^']*)'", block))


def main():
    names, ids = regions(), all_games()
    limit = int(os.environ.get('LIMIT') or 0)
    if limit:
        ids = ids[:limit]
    batches = [ids[i:i + BATCH] for i in range(0, len(ids), BATCH)]
    print(f'{len(ids)} games, {len(names)} regions, {len(batches) * len(names)} requests', flush=True)

    # For each game, one entry per region: list = price, None = not sold, 0 = could not check.
    prices = {i: [0] * len(names) for i in ids}
    failed = 0
    for r, cc in enumerate(names):
        for batch in batches:
            data = steam('https://store.steampowered.com/api/appdetails?filters=price_overview'
                         f'&cc={cc}&appids=' + ','.join(map(str, batch)))
            if data is None:
                failed += 1
                if failed > len(batches) * 2:
                    sys.exit('Steam is refusing too many requests. Keeping the old prices.')
                continue
            for i in batch:
                game = data.get(str(i)) or {}
                p = game.get('success') and isinstance(game.get('data'), dict) and game['data'].get('price_overview')
                prices[i][r] = [p['currency'], p['initial'], p['final'], p['discount_percent'],
                                p['initial_formatted'], p['final_formatted']] if p else None
        print(f'{cc} done', flush=True)

    rates = get('https://open.er-api.com/v6/latest/USD')['rates']
    os.makedirs('data', exist_ok=True)
    shards = [{} for _ in range(SHARDS)]
    for i, row in prices.items():
        shards[i % SHARDS][i] = row
    meta = {'checkedAt': int(time.time() * 1000), 'regions': list(names.values()), 'rates': rates}
    for n, shard in enumerate(shards):  # each file carries its own date and rates
        with open(f'data/{n}.json', 'w', encoding='utf-8') as f:
            json.dump({**meta, 'games': shard}, f, ensure_ascii=False, separators=(',', ':'))
    print(f'Saved. {failed} requests failed.')


main()
