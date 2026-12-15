#!/usr/bin/env python3
"""
Robot katalog (dijalankan GitHub Actions, lihat .github/workflows/info-produk.yml).

1. Info resmi produk dari eigeradventure.com (deskripsi, fitur, teknologi, material, dimensi,
   perawatan, garansi, panduan ukuran) -> info/<generic>.json + info/index.json.
   Diambil bertahap & sopan (beberapa ratus artikel per putaran), artikel yang sudah ada tidak diambil ulang.
2. Tanggal pertama artikel muncul di katalog -> info/pertama.json (untuk "Baru di toko").
3. Foto produk dari eigeradventure.com untuk warna yang belum punya foto di katalog -> info/foto.json
   (kunci "generic.kodewarna", berisi daftar URL foto). Dicocokkan lewat no. artikel 12 digit / nama warna.
4. Halaman pratinjau per produk p/<generic>/index.html (judul, harga & foto saat link dibagikan di WhatsApp)
   + sitemap.xml. Halaman ini langsung membuka produknya di katalog.
Tidak memakai pustaka tambahan (hanya Python standar).
"""
import json, os, re, sys, time, html, shutil, datetime, urllib.request, urllib.parse
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
REPO = os.environ.get('GITHUB_REPOSITORY', 'ecatalogue-store/product')
OWNER, NAME = REPO.split('/')
SITE = f'https://{OWNER}.github.io/{NAME}/' if NAME.lower() != f'{OWNER}.github.io'.lower() else f'https://{OWNER}.github.io/'
WEB = os.environ.get('EIGER_WEB', 'https://www.eigeradventure.com')
UA = {'User-Agent': 'Mozilla/5.0 (katalog toko; robot info produk)', 'Accept': 'application/json,text/html'}
MAKS_ARTIKEL = int(os.environ.get('MAKS_ARTIKEL', '300'))   # artikel baru dicari per putaran
BATAS_DETIK = int(os.environ.get('BATAS_DETIK', '1500'))     # batas waktu pencarian satu putaran
ULANG_HARI = 14                                              # artikel yang belum ketemu dicoba lagi setelah 14 hari
SEJALAN = 4                                                  # permintaan bersamaan (dibuat kecil supaya sopan)
WIB = datetime.timezone(datetime.timedelta(hours=7))
HARI_INI = datetime.datetime.now(WIB).strftime('%Y-%m-%d')
MULAI = time.time()

def baca(path, bawaan):
    try:
        with open(path, encoding='utf-8') as f: return json.load(f)
    except Exception: return bawaan

def tulis(path, obj, rapi=False):
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    teks = json.dumps(obj, ensure_ascii=False, separators=(',', ':') if not rapi else None, indent=1 if rapi else None)
    lama = None
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f: lama = f.read()
    if lama != teks:
        with open(path, 'w', encoding='utf-8') as f: f.write(teks)

def ambil(url, json_=True, coba=2):
    for i in range(coba):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=25) as r:
                t = r.read().decode('utf-8', 'replace')
                return (r.status, json.loads(t) if json_ else t)
        except urllib.error.HTTPError as e:
            if e.code in (403, 429): return (e.code, None)
            if e.code == 404: return (404, None)
        except Exception:
            pass
        time.sleep(1.5 * (i + 1))
    return (0, None)

# ---------- nama artikel toko -> kata pencarian di eigeradventure ----------
def nama_eiger(n):
    s = ' ' + re.sub(r'[^A-Z0-9.]+', ' ', str(n or '').upper()) + ' '
    for a, b in [(' JR ', ' JUNIOR '), (' WS ', ' WOMEN '), (' MENS ', ' MEN '), (' MS ', ' MEN '), (' JKT ', ' JACKET '), (' TEES ', ' TEE '), (' T SHIRT ', ' TEE ')]:
        s = s.replace(a, b)
    return re.sub(r'\s+', ' ', s).strip()
def nama_inti(n): return re.sub(r' \d+\.\d+$', '', nama_eiger(n)).strip()
def kata_cari(n):
    n = re.sub(r'\s+', ' ', re.sub(r'["\']', ' ', str(n or ''))).strip()
    inti = nama_inti(n)
    pendek = ' '.join([w for w in inti.split(' ') if len(w) > 1 and w not in ('JUNIOR', 'WOMEN', 'MEN', 'EIGER')][:3])
    w = [x for x in re.sub(r'^(EIGER|WS)\s+', '', n, flags=re.I).split(' ') if len(x) > 1]
    dua = ' '.join(w[:2])
    out = []
    for q in [n, nama_eiger(n), inti, pendek, dua]:
        if q and len(q) > 2 and q not in out: out.append(q)
    return out[:5]

def teks_bersih(h):
    s = str(h or '')
    s = re.sub(r'<\s*(br|/p|/li|/div|/h\d)\s*/?>', '\n', s, flags=re.I)
    s = re.sub(r'<li[^>]*>', '\n• ', s, flags=re.I)
    s = re.sub(r'<[^>]+>', '', s)
    s = html.unescape(s)
    baris = [re.sub(r'[ \t]+', ' ', b).strip() for b in s.split('\n')]
    return '\n'.join([b for b in baris if b])[:3000]

BID = None
def build_id(baru=False):
    global BID
    if BID and not baru: return BID
    st, t = ambil(WEB + '/', json_=False)
    m = re.search(r'"buildId":"([^"]+)"', t or '')
    if not m: raise RuntimeError('buildId eigeradventure tidak ditemukan (status %s)' % st)
    BID = m.group(1)
    return BID

def data_list(j):
    out = []
    for q in (((j or {}).get('pageProps') or {}).get('dehydratedState') or {}).get('queries') or []:
        d = (q.get('state') or {}).get('data') or {}
        if isinstance(d.get('data'), list): out += [x.get('attributes') or {} for x in d['data']]
    return out

def cari(q):
    url = f'{WEB}/_next/data/{build_id()}/id/products.json?search=' + urllib.parse.quote(q)
    st, j = ambil(url)
    if st == 404:
        url = f'{WEB}/_next/data/{build_id(True)}/id/products.json?search=' + urllib.parse.quote(q)
        st, j = ambil(url)
    return st, data_list(j) if j else []

def detail(slug):
    url = f'{WEB}/_next/data/{build_id()}/id/d/' + urllib.parse.quote(slug) + '.json'
    st, t = ambil(url, json_=False)
    if st == 404:
        url = f'{WEB}/_next/data/{build_id(True)}/id/d/' + urllib.parse.quote(slug) + '.json'
        st, t = ambil(url, json_=False)
    if not t: return st, None, ''
    sg = re.search(r'"sizeGuide"\s*:\s*"(https://d1yutv2xslo29o\.cloudfront\.net/[^"?]+\.(?:jpe?g|png|webp))"', t, re.I)
    a = None
    try:
        for q in ((json.loads(t).get('pageProps') or {}).get('dehydratedState') or {}).get('queries') or []:
            d = ((q.get('state') or {}).get('data') or {}).get('data')
            if isinstance(d, dict) and d.get('attributes'):
                x = d['attributes']
                if x.get('description') or x.get('features') or x.get('material'): a = x; break
    except Exception: a = None
    sgu = sg.group(1) if sg else ''
    if not sgu and a and re.match(r'^https://d1yutv2xslo29o\.cloudfront\.net/\S+\.(jpe?g|png|webp)$', str(a.get('sizeGuide') or ''), re.I): sgu = a['sizeGuide']
    return st, a, sgu

# ---------- foto produk ----------
FOTO_RE = re.compile(r'^https://[a-z0-9.-]*(?:cloudfront\.net|eigeradventure\.com)/\S+?\.(?:jpe?g|png|webp)(?:\?\S*)?$', re.I)
LEWATI = ('technolog', 'sizeguide', 'size_guide', 'activity', 'banner', 'icon', 'logo', 'seo', 'breadcrumb', 'related', 'recommend', 'category', 'brand', 'meta', 'campaign', 'promo')
# kode warna toko -> kata warna (Inggris/Indonesia) yang mungkin dipakai situs
WARNA = {'BLK': 'black hitam', 'WHT': 'white putih', 'OWH': 'off white', 'NAV': 'navy', 'BLU': 'blue biru', 'DBL': 'dark blue', 'LBL': 'light blue',
  'GRY': 'grey gray abu', 'LGY': 'light grey light gray', 'DGR': 'dark grey dark gray', 'CHR': 'charcoal', 'OLI': 'olive', 'DOL': 'dark olive',
  'GRE': 'green hijau', 'DGN': 'dark green', 'KHK': 'khaki', 'BEI': 'beige', 'BGE': 'beige', 'CRE': 'cream krem', 'BRW': 'brown coklat',
  'DBR': 'dark brown', 'TAN': 'tan', 'RED': 'red merah', 'MAR': 'maroon', 'BUR': 'burgundy', 'ORA': 'orange oranye', 'YEL': 'yellow kuning',
  'MUS': 'mustard', 'PNK': 'pink', 'PUR': 'purple ungu', 'LIL': 'lilac', 'TOS': 'tosca', 'TEA': 'teal', 'MIN': 'mint', 'SGE': 'sage',
  'PEC': 'peach', 'SAL': 'salmon', 'CAF': 'cafe', 'COF': 'coffee', 'TAU': 'taupe', 'DPI': 'dark pink fuchsia', 'LPI': 'light pink',
  'DTE': 'dark teal', 'SIL': 'silver', 'GBR': 'grey brown', 'MGY': 'medium grey mid grey grey', 'DKG': 'dark grey', 'DEG': 'dark grey', 'CGR': 'charcoal grey',
  'SBL': 'sky blue', 'BBY': 'baby blue', 'CYN': 'cyan', 'OCE': 'ocean', 'TUR': 'turquoise', 'LGE': 'light green', 'LIM': 'lime', 'DRE': 'dark red',
  'WIN': 'wine', 'DYL': 'dark yellow', 'FUC': 'fuchsia', 'MAG': 'magenta', 'DPU': 'dark purple', 'VIO': 'violet', 'LBR': 'light brown', 'CLY': 'clay',
  'MAU': 'mauve', 'SGE': 'sage', 'NOC': 'no color', 'CML': 'camel', 'STO': 'stone', 'SND': 'sand', 'IVO': 'ivory', 'GLD': 'gold'}
FOTO_VER = 2

def rapi_foto(urls):
    """Satu foto per gambar: buang versi small/thumbnail, utamakan file asli (jpg/png), lalu webp."""
    grup = {}
    for u in urls:
        if re.search(r'/(small|thumbnail|thumb|xs|icon)/', u, re.I): continue
        h = re.sub(r'\.[a-z]+(\?.*)?$', '', u.rsplit('/', 1)[-1].lower())
        skor = (0 if re.search(r'\.(jpe?g|png)(\?|$)', u, re.I) else 1, 0 if '/web/' not in u else 1)
        if h not in grup or skor < grup[h][0]: grup[h] = (skor, u, len(grup))
    return [v[1] for v in sorted(grup.values(), key=lambda v: v[2])]

def _varian(o, kunci, calon):
    """Telusuri JSON: kembalikan (foto, sku12, teks warna) dari subtree; simpan subtree yang punya foto sebagai calon varian."""
    if isinstance(o, str):
        if FOTO_RE.match(o): return [o], set(), set()
        if re.fullmatch(r'\d{12}', o): return [], {o}, set()
        return [], set(), set()
    if isinstance(o, list):
        F, K, W = [], set(), set()
        for x in o:
            f, k, w = _varian(x, kunci, calon); F += f; K |= k; W |= w
        return F, K, W
    if isinstance(o, dict):
        F, K, W = [], set(), set()
        for k, v in o.items():
            kl = str(k).lower()
            if any(x in kl for x in LEWATI): continue
            if ('color' in kl or 'warna' in kl or 'colour' in kl) and isinstance(v, (str, int)): W.add(str(v).strip().lower())
            if isinstance(v, dict) and ('color' in kl or 'warna' in kl):
                for vv in v.values():
                    if isinstance(vv, str): W.add(vv.strip().lower())
            f, kk, w = _varian(v, kl, calon); F += f; K |= kk; W |= w
        if F and (K or W): calon.append((F, K, W))
        return F, K, W
    return [], set(), set()

def foto_dari(t, item):
    """Foto per warna katalog dari JSON halaman produk eigeradventure."""
    try: j = json.loads(t)
    except Exception: return {}
    calon = []
    semua, _, _ = _varian(j, '', calon)
    semua = list(dict.fromkeys(semua))
    calon.sort(key=lambda c: len(c[0]))          # varian paling spesifik dulu
    out = {}
    cols = item.get('c') or []
    for c in cols:
        if c.get('im'): continue
        g, k = item['g'], c['k']
        arts = {g + a for x in (c.get('a') or []) for a in str(x).split('/') if a}
        kata = (WARNA.get(k, '') + ' ' + k.lower()).split()
        pilih = None
        for F, K, W in calon:
            if arts and K & arts: pilih = F; break
        if not pilih:
            for F, K, W in calon:
                if any(w == k.lower() or any(kt == w or (len(kt) > 3 and kt in w.split()) for kt in kata) for w in W): pilih = F; break
        if not pilih and len(cols) == 1 and semua: pilih = semua
        if pilih:
            pilih = rapi_foto(list(dict.fromkeys(pilih)))
            if pilih: out[g + '.' + k] = pilih[:5]
    return out

def ringkas(o, d=0):
    """Ringkasan struktur JSON (untuk memperbaiki pencocokan foto bila situs berubah)."""
    if d > 9: return '…'
    if isinstance(o, dict): return {k: ringkas(v, d + 1) for k, v in list(o.items())[:60]}
    if isinstance(o, list): return [ringkas(x, d + 1) for x in o[:2]] + ([f'({len(o)} item)'] if len(o) > 2 else []) if o else []
    if isinstance(o, str): return o[:90]
    return o

def info_dari(a, sg, slug):
    tek = []
    for t in (a.get('technology') or [])[:8]:
        if not t or not t.get('title'): continue
        ic = str(t.get('iconUrl') or '')
        tek.append({'t': str(t['title'])[:60], 'd': teks_bersih(t.get('description'))[:300], 'i': ic if ic.startswith('https://d1yutv2xslo29o.cloudfront.net/') else ''})
    o = {'d': teks_bersih(a.get('description') or a.get('shortDescription')), 'f': teks_bersih(a.get('features')), 'm': teks_bersih(a.get('material')),
         'dm': teks_bersih(a.get('dimension')), 'b': re.sub(r'[^\d.]', '', str(a.get('weight') or ''))[:8], 'p': teks_bersih(a.get('careInstruction')),
         't': tek, 'w': 1 if a.get('isLifetimeWarranty') else 0, 'a': ((a.get('activity') or {}).get('name') or '') if isinstance(a.get('activity'), dict) else '',
         'y': ((a.get('type') or {}).get('name') or '') if isinstance(a.get('type'), dict) else '', 'sg': sg, 'u': WEB + '/d/' + slug}
    return {k: v for k, v in o.items() if v not in ('', [], 0, None)}

def cari_artikel(item):
    """Cari 1 artikel di eigeradventure: cocok bila kode generic sama dengan skuProduct."""
    g, n = item['g'], item['n']
    blokir = 0
    for q in kata_cari(n):
        if time.time() - MULAI > BATAS_DETIK: break
        st, produk = cari(q)
        if st in (403, 429): blokir += 1; break
        p = next((x for x in produk if str(x.get('skuProduct') or '')[:9] == g and x.get('slug')), None)
        if p:
            st2, a, sg = detail(p['slug'])
            if st2 in (403, 429): return g, None, True
            if a: return g, info_dari(a, sg, p['slug']), False
            return g, {'sg': sg, 'u': WEB + '/d/' + p['slug']} if sg else None, False
        time.sleep(0.4)
    return g, None, blokir > 0

def utama():
    K = baca('katalog.json', None)
    if not K or not K.get('items'): print('katalog.json belum ada'); return
    items = K['items']
    gens = [it['g'] for it in items]
    os.makedirs('info', exist_ok=True)

    # ---- 1. tanggal pertama muncul (Baru di toko) ----
    pertama = baca('info/pertama.json', None)
    if pertama is None:
        pertama = {g: '' for g in gens}          # putaran pertama = stok awal, tidak dianggap baru
    for g in gens:
        if g not in pertama: pertama[g] = HARI_INI
    tulis('info/pertama.json', pertama)

    # ---- 2. info resmi eigeradventure ----
    status = baca('info/status.json', {})
    batas = (datetime.datetime.now(WIB) - datetime.timedelta(days=ULANG_HARI)).strftime('%Y-%m-%d')
    antre = [it for it in items if it['g'] not in status or (status[it['g']][0] == 'no' and status[it['g']][1] < batas)]
    antre = antre[:MAKS_ARTIKEL]
    ketemu = blok = 0
    if antre:
        try:
            build_id()
            with ThreadPoolExecutor(SEJALAN) as ex:
                for g, info, blokir in ex.map(cari_artikel, antre):
                    if blokir: blok += 1; continue
                    if info:
                        tulis(f'info/{g}.json', info); status[g] = ['ok', HARI_INI]; ketemu += 1
                    else:
                        status[g] = ['no', HARI_INI]
                    if blok >= SEJALAN * 3: break
        except Exception as e:
            print('Pencarian info dihentikan:', e)
    tulis('info/status.json', status)
    idx = {}
    for g in gens:
        if status.get(g, [''])[0] == 'ok' and os.path.exists(f'info/{g}.json'):
            sg = baca(f'info/{g}.json', {}).get('sg', '')
            idx[g] = sg
    tulis('info/index.json', idx)
    print(f'Info produk: {len(antre)} dicek, {ketemu} ketemu, {blok} ditolak situs; total punya info: {len(idx)} dari {len(gens)}')

    # ---- 3. foto dari eigeradventure untuk warna tanpa foto ----
    foto = baca('info/foto.json', {})
    fst = baca('info/foto_status.json', {})
    if fst.get('_v') != FOTO_VER:
        # aturan pencocokan diperbarui: coba lagi yang belum ketemu, rapikan foto lama, perbarui contoh struktur
        fst = {k: v for k, v in fst.items() if k != '_v' and v[0] == 'ok'}
        foto = {k: rapi_foto(v)[:5] for k, v in foto.items()}
        try: os.remove('info/_contoh_foto.json')
        except Exception: pass
    fst['_v'] = FOTO_VER
    perlu = []
    for it in items:
        st = status.get(it['g'])
        if not st or st[0] != 'ok': continue
        kosong = [c for c in (it.get('c') or []) if not c.get('im') and (it['g'] + '.' + c['k']) not in foto]
        kosong = [c for c in kosong if (it['g'] + '.' + c['k']) not in fst or (fst[it['g'] + '.' + c['k']][0] == 'no' and fst[it['g'] + '.' + c['k']][1] < batas)]
        if kosong: perlu.append(it)
    perlu = perlu[:int(os.environ.get('MAKS_FOTO', '250'))]
    dapat = 0
    def ambil_foto(it):
        u = baca(f'info/{it["g"]}.json', {}).get('u', '')
        slug = u.rsplit('/d/', 1)[-1] if '/d/' in u else ''
        if not slug or time.time() - MULAI > BATAS_DETIK + 600: return it, None, None
        url = f'{WEB}/_next/data/{build_id()}/id/d/' + urllib.parse.quote(slug) + '.json'
        st, t = ambil(url, json_=False)
        if st == 404:
            st, t = ambil(f'{WEB}/_next/data/{build_id(True)}/id/d/' + urllib.parse.quote(slug) + '.json', json_=False)
        return it, t, st
    if perlu:
        try:
            build_id()
            contoh = os.path.exists('info/_contoh_foto.json')
            with ThreadPoolExecutor(SEJALAN) as ex:
                for it, t, st in ex.map(ambil_foto, perlu):
                    if st in (403, 429) or t is None: continue
                    hasil = foto_dari(t, it)
                    if not contoh:
                        try:
                            a = None
                            for q in ((json.loads(t).get('pageProps') or {}).get('dehydratedState') or {}).get('queries') or []:
                                d = ((q.get('state') or {}).get('data') or {}).get('data')
                                if isinstance(d, dict) and d.get('attributes'): a = d['attributes']; break
                            tulis('info/_contoh_foto.json', {'g': it['g'], 'warna_katalog': [[c['k'], c.get('a')] for c in it.get('c') or []], 'hasil': hasil, 'atribut': ringkas(a)}, True); contoh = True
                        except Exception: pass
                    for c in it.get('c') or []:
                        if c.get('im'): continue
                        key = it['g'] + '.' + c['k']
                        if key in hasil: foto[key] = hasil[key]; fst[key] = ['ok', HARI_INI]; dapat += 1
                        else: fst[key] = ['no', HARI_INI]
        except Exception as e:
            print('Pencarian foto dihentikan:', e)
    # buang foto warna yang sudah punya foto sendiri di katalog / sudah tidak ada
    ada_k = {it['g'] + '.' + c['k']: bool(c.get('im')) for it in items for c in (it.get('c') or [])}
    foto = {k: v for k, v in foto.items() if k in ada_k and not ada_k[k]}
    tulis('info/foto.json', foto)
    tulis('info/foto_status.json', fst)
    print(f'Foto: {len(perlu)} produk dicek, {dapat} warna dapat foto; total warna dengan foto dari situs: {len(foto)}')

    # ---- 4. halaman pratinjau per produk + sitemap ----
    bases = K.get('bases') or ['https://id-live.slatic.net/p/']
    def foto(code):
        m = re.match(r'^(?:(\d+):)?([0-9a-f]{32})$', str(code or ''))
        if m:
            b = bases[int(m.group(1) or 0)] if int(m.group(1) or 0) < len(bases) else None
            return (b + m.group(2) + '.jpg') if b else ''
        return code if str(code).startswith('https://') else ''
    rp = lambda n: 'Rp' + f'{int(round(n)):,}'.replace(',', '.')
    FOTO = baca('info/foto.json', {})
    os.makedirs('p', exist_ok=True)
    ada = set()
    for it in items:
        g = it['g']; cols = it.get('c') or []
        if not cols: continue
        c = next((x for x in cols if x.get('im')), cols[0])
        net = min(round(x['p'] * (100 - (x.get('d') or 0)) / 100) for x in cols)
        dmax = max((x.get('d') or 0) for x in cols)
        nama = re.sub(r'\s+', ' ', str(it.get('n') or g)).strip().title()
        judul = f'{nama} · {rp(net)}' + (f' (diskon {dmax}%)' if dmax else '')
        ket = 'Cek warna, ukuran & stok di toko terdekat area Jogja, Solo Raya & Kedu. Tanya langsung lewat WhatsApp.'
        img = foto((c.get('im') or [''])[0]) or (FOTO.get(g + '.' + c['k']) or [''])[0] or next(((FOTO.get(g + '.' + x['k']) or [''])[0] for x in cols if FOTO.get(g + '.' + x['k'])), '')
        url = f'{SITE}p/{g}/'
        tujuan = f'{SITE}#p={g}-{c["k"]}'
        e = html.escape
        hal = f'''<!doctype html>
<html lang="id"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(judul)} | Katalog Produk</title>
<meta name="description" content="{e(ket)}">
<link rel="canonical" href="{e(url)}">
<meta property="og:type" content="product"><meta property="og:site_name" content="Katalog Produk">
<meta property="og:locale" content="id_ID"><meta property="og:url" content="{e(url)}">
<meta property="og:title" content="{e(judul)}"><meta property="og:description" content="{e(ket)}">
{f'<meta property="og:image" content="{e(img)}"><meta property="og:image:width" content="800"><meta property="og:image:height" content="800">' if img else ''}
<meta name="twitter:card" content="summary_large_image">
<script>(function(){{var k=(location.hash||"").slice(1);location.replace({json.dumps(SITE)}+"#p={g}-"+(/^[A-Z0-9]+$/.test(k)?k:{json.dumps(c["k"])}));}})();</script>
<style>body{{font-family:system-ui,sans-serif;display:grid;place-items:center;min-height:90vh;color:#0B1B4A}}a{{color:#0F3192}}</style>
</head><body><p>Membuka produk&hellip; <a href="{e(tujuan)}">Klik di sini bila tidak terbuka</a></p></body></html>
'''
        p = f'p/{g}/index.html'
        os.makedirs(os.path.dirname(p), exist_ok=True)
        lama = open(p, encoding='utf-8').read() if os.path.exists(p) else None
        if lama != hal:
            with open(p, 'w', encoding='utf-8') as f: f.write(hal)
        ada.add(g)
    for d in os.listdir('p'):
        if d not in ada and os.path.isdir(os.path.join('p', d)): shutil.rmtree(os.path.join('p', d))
    sm = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">', f'<url><loc>{SITE}</loc></url>']
    sm += [f'<url><loc>{SITE}p/{g}/</loc></url>' for g in sorted(ada)]
    sm.append('</urlset>')
    teks = '\n'.join(sm) + '\n'
    if not os.path.exists('sitemap.xml') or open('sitemap.xml', encoding='utf-8').read() != teks:
        with open('sitemap.xml', 'w', encoding='utf-8') as f: f.write(teks)
    print(f'Halaman pratinjau: {len(ada)} produk')

if __name__ == '__main__':
    utama()
