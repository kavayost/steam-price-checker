"""Saves every game's price in every region to data/. GitHub runs this once a day."""
import glob, gzip, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request

SHARDS = 500   # must match SHARDS in index.html
BATCH = 300    # games per request to Steam; it answers HTTP 500 above roughly 400
PAUSE = 1.6    # seconds between requests, to stay under Steam's limit
errors = 0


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
            if getattr(err, 'code', None) == 500:  # something in this batch: waiting won't help
                print('  HTTP 500, splitting the batch', flush=True)
                return None
            print('  request failed:', getattr(err, 'code', type(err).__name__), flush=True)
            if wait is None:
                return None
            time.sleep(wait)


def fetch(cc, batch):
    """{game id: Steam's answer}. A batch Steam chokes on is split until only the bad games are left."""
    data = steam('https://store.steampowered.com/api/appdetails?filters=price_overview'
                 f'&cc={cc}&appids=' + ','.join(map(str, batch)))
    if data is not None:
        return data
    if len(batch) == 1:
        print(f'  no answer for game {batch[0]} in {cc}', flush=True)
        return {}
    global errors
    errors += 1
    if errors > 3000:
        sys.exit('Steam keeps failing. Keeping the old prices.')
    half = len(batch) // 2
    return {**fetch(cc, batch[:half]), **fetch(cc, batch[half:])}


def all_games(names=None):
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
        if names is not None:
            names += [[app['appid'], app['name']] for app in data.get('apps', []) if app.get('name')]
        if not data.get('have_more_results'):
            return ids
        last = data['last_appid']


def regions():
    """The region list in worker.js, so it is kept in one place."""
    src = open('worker.js', encoding='utf-8').read()
    block = src.split('const REGIONS = {', 1)[1].split('};', 1)[0]
    return dict(re.findall(r"(\w\w): '([^']*)'", block))


def collect(part, parts):
    """Fetches every game for one share of the regions and writes part-N.json.gz."""
    names, ids = regions(), all_games()
    mine = list(names)[part::parts]
    print(f'Steam lists {len(ids)} games.', flush=True)
    limit = int(os.environ.get('LIMIT') or 0)
    if limit:
        ids = ids[:limit]
    batches = [ids[i:i + BATCH] for i in range(0, len(ids), BATCH)]
    print(f'{len(ids)} games, {len(mine)} regions, {len(batches) * len(mine)} requests', flush=True)

    # For each game, one entry per region: list = price, None = not sold, 0 = could not check.
    prices = {i: {} for i in ids}
    failed = 0
    # Does Steam answer this computer at all?
    if steam('https://store.steampowered.com/api/appdetails?filters=price_overview&cc=US&appids=620') is None:
        sys.exit('Steam does not answer even a single game from here. Keeping the old prices.')
    print('Single game check passed.', flush=True)
    for cc in mine:
        r = list(names).index(cc)
        for batch in batches:
            data = fetch(cc, batch)
            for i in batch:
                if str(i) not in data:
                    failed += 1
                    continue
                game = data[str(i)] or {}
                p = game.get('success') and isinstance(game.get('data'), dict) and game['data'].get('price_overview')
                prices[i][r] = [p['currency'], p['initial'], p['final'], p['discount_percent'],
                                p['initial_formatted'], p['final_formatted']] if p else None
        print(f'{cc} done', flush=True)

    if failed > len(ids) * len(mine) * 0.2:
        sys.exit('Too many prices are missing. Keeping the old ones.')

    with gzip.open(f'part-{part}.json.gz', 'wt', encoding='utf-8') as f:
        json.dump(prices, f, ensure_ascii=False, separators=(',', ':'))
    print(f'Done. {failed} prices could not be checked.')


def merge(parts):
    """Joins the parts into the files the website reads."""
    names = regions()
    files = glob.glob('part-*.json.gz')
    if len(files) != parts:
        sys.exit(f'Expected {parts} parts, found {len(files)}. Keeping the old prices.')
    prices = {}
    for name in files:
        with gzip.open(name, 'rt', encoding='utf-8') as f:
            for i, found in json.load(f).items():
                row = prices.setdefault(int(i), [0] * len(names))
                for r, price in found.items():
                    row[int(r)] = price
    rates = get('https://open.er-api.com/v6/latest/USD')['rates']
    os.makedirs('data', exist_ok=True)
    shards = [{} for _ in range(SHARDS)]
    for i, row in prices.items():
        shards[i % SHARDS][i] = row
    meta = {'checkedAt': int(time.time() * 1000), 'regions': list(names.values()), 'rates': rates}
    for n, shard in enumerate(shards):  # each file carries its own date and rates
        with open(f'data/{n}.json', 'w', encoding='utf-8') as f:
            json.dump({**meta, 'games': shard}, f, ensure_ascii=False, separators=(',', ':'))
    print(f'Saved {len(prices)} games.')


def save_names():
    """The list the website searches, so searching asks Steam nothing."""
    names = []
    all_games(names)
    os.makedirs('data', exist_ok=True)
    with open('data/names.json', 'w', encoding='utf-8') as f:
        json.dump(names, f, ensure_ascii=False, separators=(',', ':'))
    print(f'Saved {len(names)} names.')


# python update.py names      only the list of game names
# python update.py            everything in one go
# python update.py PART N     share PART (from 0) of N
# python update.py merge N    join N shares
args = sys.argv[1:]
if args == ['names']:
    save_names()
elif not args:
    collect(0, 1)
    merge(1)
elif args[0] == 'merge':
    merge(int(args[1]))
else:
    collect(int(args[0]), int(args[1]))
