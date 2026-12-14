# ============================================================
# Forge Neo 起動＝T4用の起動（2026-12-09 田口さん決定：L4/A100 は今の起動 setup.py、T4 はこちら。2本を分けて使う）
#   ・WebUI本体・実行環境・拡張機能は内蔵ディスク（/content）に毎回入れる
#     ＝ドライブの今の環境（stable-diffusion-webui）には書き込まない（記録ファイル1つだけ追記する）
#   ・モデル・LoRA・VAE・embeddings はドライブの今の場所をそのまま読む（コピーしない）
#   ・保存先・日本語化・プロンプトなどは、今の起動の設定から引き継ぐ
#   ・T4 での実測（2026-12-09 田口さん）：1枚 約57秒（今の起動は約73秒）。起動は約10分
# 本体の正本: https://github.com/akiterupapa-cpu/sd-colab-setup （forge_neo.py）
#   forge_test.py は試験用の入口で、中身はこのファイルを取ってきて動かすだけ
# ★IPythonのマジック（!・%）は書かない。python3 -m py_compile で検算できる状態を保つ
# ============================================================
import os, re, json, time, shutil, subprocess, threading, urllib.request, urllib.error

FORGE_NEO_VERSION = '2026-12-14a'
FORGE_REPO = 'https://github.com/Haoming02/sd-webui-forge-classic'
FORGE_COMMIT = '3e6168c3ccf13c5dd66efd31570ee3f4313f2eb4'   # 2026-12-06 の版で固定（中身の差し替えを防ぐ）
FORGE_DIR = '/content/forge-neo'
VENV_DIR = '/content/forge_venv'
WEBUI_DIR = '/content/drive/MyDrive/stable-diffusion-webui'   # 今の環境（読むだけ）
_T0 = time.time()

print('=' * 54)
print(f'  T4用 Forge Neo 起動　版：{FORGE_NEO_VERSION}')
print('=' * 54)


_A1111_KEYS = {
    'FIXED_PROMPT_PREFIX': 'txt2img/Prompt/value', 'FIXED_NEGATIVE': 'txt2img/Negative prompt/value',
    'DEF_WIDTH': 'txt2img/Width/value', 'DEF_HEIGHT': 'txt2img/Height/value',
    'DEF_CFG': 'txt2img/CFG Scale/value',
    'DEF_STEPS': 'customscript/sampler.py/txt2img/Sampling steps/value',
    'DEF_SAMPLER': 'customscript/sampler.py/txt2img/Sampling method/value',
    'DEF_HIRES': 'txt2img/Hires. fix/value', 'DEF_UPSCALER': 'txt2img/Upscaler/value',
    'DEF_UPSCALE_BY': 'txt2img/Upscale by/value', 'DEF_HIRES_STEPS': 'txt2img/Hires steps/value',
    'DEF_DENOISE': 'txt2img/Denoising strength/value',
}
_a1111_ui = None


def _opt(name, default):
    """いつもの設定を読む（2026-12-09g）。
    ①1セル目を同じランタイムで動かしていればその値 ②無ければ、いつもの起動が最後に
    ドライブへ書いた ui-config.json（＝1セル目の設定がそのまま入っている）③それも無ければ既定値"""
    global _a1111_ui
    # ★空欄・0 は「いつもの起動と同じ」の意味（配布セルの欄を空けておけば、各自の1セル目の値を使う）
    #   ただし True/False のチェック欄は、False も本人が選んだ値として使う（False == 0 に注意）
    if name in globals():
        _g = globals()[name]
        if isinstance(_g, bool) or _g not in ('', None, 0):
            return _g
    if _a1111_ui is None:
        try:
            with open('/content/drive/MyDrive/stable-diffusion-webui/ui-config.json', encoding='utf-8') as f:
                _a1111_ui = json.load(f)
        except Exception:
            _a1111_ui = {}
    v = _a1111_ui.get(_A1111_KEYS.get(name, ''), None)
    return default if v is None else v


def sh(cmd, quiet=False):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if r.returncode != 0 and not quiet:
        print(((r.stdout or '') + (r.stderr or '')).strip()[-3000:])
    return r.returncode


def _fmt(sec):
    sec = max(0, int(sec))
    return f'{sec // 60}分{sec % 60:02d}秒'


# ===== GPU =====
try:
    _gname = subprocess.run('nvidia-smi --query-gpu=name,driver_version --format=csv,noheader',
                            shell=True, capture_output=True, text=True, timeout=30).stdout.strip()
except Exception:
    _gname = ''
if not _gname:
    raise SystemExit('【中断】GPUが見つかりません。「ランタイム」→「ランタイムのタイプを変更」で GPU を選んでください')
_gpu_name, _, _driver = [x.strip() for x in _gname.partition(',')]
print(f'GPU：{_gpu_name}（ドライバ {_driver}）')
if 'T4' not in _gpu_name:
    print(f'【参考】このセルは T4 用です。いま {_gpu_name} なので、いつもの起動（L4・A100用）の方が向いています（このまま続けても使えます）')
if 'T4' in _gpu_name and bool(_opt('T4なら止める', False)):
    # ★今の起動（setup.py）と同じ。GPUの種類はコードでは選べない（Colab側が割り当てる）
    print('\n【中断】T4 が割り当てられたので止めました（「T4なら止める」がオンのため）')
    print('  ・「ランタイム」→「ランタイムのタイプを変更」で L4 か A100 を選んで、もう一度▶を押してください')
    print('  ・混んでいる時間は T4 しか割り当てられないことがあります。時間をおくか、チェックを外してT4で使ってください')
    try:
        from google.colab import runtime
        runtime.unassign()
    except Exception:
        pass
    raise SystemExit('T4 のため止めました')

# ===== ドライブ =====
from google.colab import drive
try:
    drive.mount('/content/drive')
    os.listdir('/content/drive/MyDrive')
except Exception as e:
    _hint = ''
    if 'credential propagation' in str(e):
        _hint = ('  ★メニューの「すべてのセルを実行」ではなく、このセルの左の▶を押して実行してください\n')
    raise SystemExit(f'\n【中断】Googleドライブにアクセスできません（{e}）\n' + _hint +
                     '  1. 「ランタイム」→「ランタイムを接続解除して削除」\n'
                     '  2. つなぎ直して、このセルの左の▶をもう一度押してください\n')
if not os.path.isdir(os.path.join(WEBUI_DIR, 'models', 'Stable-diffusion')):
    raise SystemExit(f'【中断】今のモデルの置き場所が見つかりません：{WEBUI_DIR}/models/Stable-diffusion\n'
                     '  先に、いつもの起動（1セル目）で1回 Stable Diffusion を立ち上げてください')
try:
    _s = os.statvfs('/content/drive/MyDrive')
    _free_gb = _s.f_bavail * _s.f_frsize / (1024 ** 3)
    print(f'ドライブの空き容量：約 {_free_gb:.1f} GB')
    if _free_gb < 3:
        print('【注意】ドライブの空き容量が少なすぎます。3GB以上空けないと、画像を保存できません')
except Exception:
    pass

# ===== 記録（止まった時に、何が起きたかを後から見られるように） =====
#   今の起動と同じファイルに追記する（setup.py の SESSION_LOG と同じ場所）
SESSION_LOG = os.path.join(WEBUI_DIR, '_session_log.txt')


def _log(line):
    try:
        jst = time.strftime('%m/%d %H:%M', time.gmtime(time.time() + 9 * 3600))
        with open(SESSION_LOG, 'a', encoding='utf-8') as _lf:
            _lf.write(f'{jst}  {line}\n')
    except Exception:
        pass


try:
    with open(SESSION_LOG, encoding='utf-8') as _lf:
        _prev = [l for l in _lf.read().splitlines() if l.strip()]
    if _prev:
        print('-' * 54)
        print('  前回の最後の記録')
        for _l in _prev[-2:]:
            print(f'  {_l}')
        print('-' * 54)
except Exception:
    pass
_log(f'===== Forge Neo 起動 (版 {FORGE_NEO_VERSION}) GPU {_gpu_name} =====')

# ===== 自動切断（今の起動と同じ選び方） =====
_cut_map = {"無制限": -1, "1時間": 3600, "2時間": 7200, "3時間": 10800,
            "4時間": 14400, "6時間": 21600, "8時間": 28800}
_cut_label = str(_opt('自動切断', '無制限'))
_cut_sec = _cut_map.get(_cut_label, -1)
_prev_timer = globals().get('_auto_cut_timer')
if _prev_timer is not None:
    try:
        _prev_timer.cancel()
    except Exception:
        pass
_auto_cut_timer = None
if _cut_sec != -1:
    from google.colab import runtime
    _auto_cut_timer = threading.Timer(_cut_sec, runtime.unassign)
    _auto_cut_timer.daemon = True
    _auto_cut_timer.start()
    print(f'自動切断：{_cut_label}後に切断します')

# ===== uv（部品を速く入れる道具）と Python 3.13 =====
#   Forge Neo は Python 3.13 前提。uv で 3.13 の実行環境を作る（無ければ uv が取ってくる）
print('[1/5] 実行環境を作っています…')
if sh('pip install -q uv') != 0 or not shutil.which('uv'):
    raise SystemExit('【中断】uv を入れられませんでした（上の赤い文字を田口さんに送ってください）')
if os.path.exists(VENV_DIR):
    shutil.rmtree(VENV_DIR)
if sh(f'uv venv "{VENV_DIR}" --python 3.13 --seed -q') != 0 or not os.path.exists(f'{VENV_DIR}/bin/python'):
    raise SystemExit('【中断】Python 3.13 の実行環境を作れませんでした（上の赤い文字を田口さんに送ってください）')
VENV_PY = f'{VENV_DIR}/bin/python'

# ===== Forge Neo 本体（内蔵ディスク・毎回取り直す） =====
print('[2/5] Forge Neo を取得しています…')
if os.path.exists(FORGE_DIR):
    shutil.rmtree(FORGE_DIR)
if sh(f'git clone -q --branch neo "{FORGE_REPO}" "{FORGE_DIR}"') != 0 \
        or sh(f'git -C "{FORGE_DIR}" checkout -q {FORGE_COMMIT}') != 0:
    raise SystemExit('【中断】Forge Neo を取得できませんでした（上の赤い文字を田口さんに送ってください）')

# ===== 拡張機能（内蔵ディスクに毎回入れる） =====
#   ControlNet は Forge Neo に最初から入っている（ControlNet Integrated）ので入れない。
#   今の起動のドライブの拡張機能フォルダは触らない（A1111用の版なので混ぜない）。
#   自分で足した辞書（タグ・ワイルドカード）だけ、ドライブから写して使う（ドライブ側は読むだけ）
_EXTS = [
    'Bing-su/adetailer',
    'adieyal/sd-dynamic-prompts',
    'AI-Creators-Society/stable-diffusion-webui-localization-ja_JP',
    'blue-pen5805/sdweb-easy-prompt-selector',
    'AlUlkesh/stable-diffusion-webui-images-browser',
    'zixaphir/Stable-Diffusion-Webui-Civitai-Helper',
    'sugarkwork/mozaikukun',
    'picobyte/stable-diffusion-webui-wd14-tagger',
]
_COPY_DATA = {   # 拡張機能名 → ドライブから写すフォルダ（利用者が自分で足す物）
    'sdweb-easy-prompt-selector': ['tags'],
    'sd-dynamic-prompts': ['wildcards'],
}
if bool(_opt('拡張機能を入れる', True)):
    print('[3/5] 拡張機能を取得しています…')
    _ext_dir = os.path.join(FORGE_DIR, 'extensions')
    os.makedirs(_ext_dir, exist_ok=True)
    _ok, _ng = [], []
    for _e in _EXTS:
        _name = _e.split('/')[-1]
        if sh(f'git clone -q --depth 1 https://github.com/{_e} "{os.path.join(_ext_dir, _name)}"', quiet=True) == 0:
            _ok.append(_name)
        else:
            _ng.append(_name)
            continue
        for _sub in _COPY_DATA.get(_name, []):
            _src = os.path.join(WEBUI_DIR, 'extensions', _name, _sub)
            if os.path.isdir(_src):
                shutil.copytree(_src, os.path.join(_ext_dir, _name, _sub), dirs_exist_ok=True)
    # 今の起動と同じ：mozaikukun の install.py は重い部品を入れて止まるので外す（setup.py と同じ扱い）
    sh(f'rm -f "{_ext_dir}/mozaikukun/install.py"', quiet=True)
    print(f'  入れた拡張機能：{len(_ok)}個' + (f'／取得できなかった物：{", ".join(_ng)}' if _ng else ''))
else:
    print('[3/5] 拡張機能は入れません（「拡張機能を入れる」がオフ）')

# ===== 今の設定を引き継ぐ（使うモデル・保存先） =====
_cfg = {}
try:
    with open(os.path.join(WEBUI_DIR, 'config.json'), encoding='utf-8') as f:
        _old = json.load(f)
    if _old.get('sd_model_checkpoint'):
        # ★2026-12-09d：今の起動は「名前 [ハッシュ]」で覚えているが、Forge Neo はこの形だと
        #   見つけられず別のモデルを使った。名前だけにして渡す
        _cfg['sd_model_checkpoint'] = re.sub(r'\s*\[[0-9a-f]+\]\s*$', '', _old['sd_model_checkpoint'])
except Exception:
    _old = {}
_out = os.path.join(WEBUI_DIR, 'outputs')
_cfg.update({
    'outdir_txt2img_samples': os.path.join(_out, 'txt2img-images'),
    'outdir_img2img_samples': os.path.join(_out, 'img2img-images'),
    'outdir_extras_samples': os.path.join(_out, 'extras-images'),
    'outdir_txt2img_grids': os.path.join(_out, 'txt2img-grids'),
    'outdir_img2img_grids': os.path.join(_out, 'img2img-grids'),
    # ★2026-12-10：「保存」ボタンと img2img の元画像の置き場も、既定のままだと Forge Neo の中
    #   （Colab の中＝切断で消える）になる。今の起動と同じドライブの場所にする
    'outdir_save': os.path.join(WEBUI_DIR, 'log', 'images'),
    'outdir_init_images': os.path.join(_out, 'init-images'),
})
# ★2026-12-09l：保存先は人によって設定画面で変えている。決め打ちすると「ドライブに保存されていない」
#   （実際は既定の場所に保存）になった。今の起動の設定に保存先・保存の形があれば、そのまま引き継ぐ
#   （setup.py の _count_new_images も同じ理由で config.json を先に見ている）
for _k in ('outdir_samples', 'outdir_txt2img_samples', 'outdir_img2img_samples', 'outdir_extras_samples',
           'outdir_grids', 'outdir_txt2img_grids', 'outdir_img2img_grids', 'outdir_save', 'outdir_init_images',
           'samples_save', 'samples_format', 'samples_filename_pattern', 'save_to_dirs', 'grid_save',
           'directories_filename_pattern', 'directories_max_prompt_words', 'save_images_add_number'):
    _v = _old.get(_k)
    if _v is None or (isinstance(_v, str) and not _v.strip()):
        continue
    if isinstance(_v, str) and _k.startswith('outdir') and not os.path.isabs(_v):
        _v = os.path.join(WEBUI_DIR, _v)   # 相対の書き方は、今の起動のフォルダから数える
    # ★2026-12-10：生徒さんから「画像が保存できない」。保存先がドライブの外（Colab の中）を
    #   指していると、切断で消える。ドライブの外を指す保存先は引き継がず、既定のドライブの場所にする
    if _k.startswith('outdir') and not os.path.realpath(_v).startswith('/content/drive/'):
        print(f'【注意】保存先がドライブの外になっていたので、ドライブに直しました（元：{_v}）')
        continue
    _cfg[_k] = _v
# 「作った画像を毎回保存する」は必ずオン（オフを引き継ぐと、作っても保存されない）
_cfg['samples_save'] = True
_save_dir = _cfg.get('outdir_samples') or _cfg['outdir_txt2img_samples']
for _d in {_save_dir, _cfg['outdir_txt2img_samples'], _cfg['outdir_save']}:
    try:
        os.makedirs(_d, exist_ok=True)
    except Exception as _e:
        print(f'【注意】保存先のフォルダを作れませんでした：{_d}（{_e}）')
# 日本語化（今の起動で使っている表示の言語）も引き継ぐ
for _k, _v in _old.items():
    if _k == 'localization' or _k.startswith('bilingual_localization'):
        _cfg[_k] = _v
# ★2026-12-09g：画面の初期値をいつもの設定にする。
#   Forge Neo は「UIの種類（sd/xl/flux）」ごとの設定が、Steps・CFG・サイズ・サンプラーを上書きする。
#   いつものモデルは SDXL 系なので「xl」を選んだ状態にし、その xl の値をいつもの設定にする
_ckpt = _cfg.get('sd_model_checkpoint')


def _preread_model():
    """★2026-12-11：モデル（約7GB）はドライブから読むので、最初の読み込みに4〜5分かかる。
    部品の準備（6〜7分）と同時に、先にファイルを読んでおく（2回目からは手元の写しから速く読める）"""
    _mdir = os.path.join(WEBUI_DIR, 'models', 'Stable-diffusion')
    _f = os.path.join(_mdir, _ckpt) if _ckpt else ''
    if not (_f and os.path.isfile(_f)):
        return
    t = time.time()
    try:
        with open(_f, 'rb') as fh:
            while fh.read(64 * 1024 * 1024):
                pass
        _log(f'モデルのファイルを先に読みました（{_fmt(time.time() - t)}）')
    except Exception as e:
        _log(f'モデルの先読みに失敗：{e}')


threading.Thread(target=_preread_model, daemon=True).start()
_cfg.update({
    'forge_preset': 'xl',
    'xl_t2i_sampler': _opt('DEF_SAMPLER', 'DPM++ 2M'),
    'xl_t2i_scheduler': 'Automatic',
    'xl_t2i_step': int(_opt('DEF_STEPS', 30)),
    'xl_t2i_hr_step': int(_opt('DEF_HIRES_STEPS', 10)),
    'xl_t2i_cfg': float(_opt('DEF_CFG', 3)),
    'xl_t2i_hr_cfg': float(_opt('DEF_CFG', 3)),
    'xl_t2i_width': int(_opt('DEF_WIDTH', 832)),
    'xl_t2i_height': int(_opt('DEF_HEIGHT', 1216)),
})
if _ckpt:
    _cfg['forge_checkpoint_xl'] = _ckpt
_uicfg = {
    'txt2img/Prompt/value': _opt('FIXED_PROMPT_PREFIX', ''),
    'txt2img/Negative Prompt/value': _opt('FIXED_NEGATIVE', ''),
    'txt2img/Hires. fix/value': bool(_opt('DEF_HIRES', True)),
    'txt2img/Upscaler/value': _opt('DEF_UPSCALER', 'Latent'),
    'txt2img/Upscale by/value': float(_opt('DEF_UPSCALE_BY', 1.5)),
    'txt2img/Hires steps/value': int(_opt('DEF_HIRES_STEPS', 10)),
    'txt2img/Denoising strength/value': float(_opt('DEF_DENOISE', 0.5)),
    'txt2img/Batch Count/maximum': 1000,   # 今の起動と同じく、Batch Count で最大1000枚
    # ★2026-12-09j：Spectrum（途中の計算を予想で省いて速くする）を最初からオン・Cache Window を最大の10に。
    #   T4で 1分13秒→約1分・画質の差は見て分からなかった（田口さん確認）
    'customscript/spectrum.py/txt2img/Spectrum Integrated/value': True,
    'customscript/spectrum.py/txt2img/Cache Window/value': 10,
}
with open(os.path.join(FORGE_DIR, 'ui-config.json'), 'w', encoding='utf-8') as f:
    json.dump(_uicfg, f, ensure_ascii=False, indent=2)

# ★2026-12-09b：Forge Neo は config.json に自分の版の印（VERSION_UID）が無いと
#   「古い版から上げた」と判断して Enter 待ちで止まる（Colabでは押せない＝EOFErrorで落ちた）。
#   印は本体のコードから読む（固定で書くと、本体の版が変わった時にまた止まる）。
try:
    _uid = re.search(r'VERSION_UID[^=]*=\s*["\']([^"\']+)["\']',
                     open(os.path.join(FORGE_DIR, 'modules', 'launch_utils.py'), encoding='utf-8').read())
    if _uid:
        _cfg['VERSION_UID'] = _uid.group(1)
except Exception:
    pass
with open(os.path.join(FORGE_DIR, 'config.json'), 'w', encoding='utf-8') as f:
    json.dump(_cfg, f, ensure_ascii=False, indent=2)
print(f'使うモデル：{_cfg.get("sd_model_checkpoint", "（最初に見つかったもの）")}')
print(f'画面の初期値：{_cfg["xl_t2i_width"]}x{_cfg["xl_t2i_height"]}・{_cfg["xl_t2i_step"]}ステップ・CFG {_cfg["xl_t2i_cfg"]}・'
      f'{_cfg["xl_t2i_sampler"]}・Hires {_uicfg["txt2img/Upscale by/value"]}倍（{_uicfg["txt2img/Upscaler/value"]}）')
print('速くする機能：Spectrum をオン（Cache Window 10）。画面の「Spectrum Integrated」で外せます')
print(f'プロンプトの初期値：{"いつものものを入れました" if _uicfg["txt2img/Prompt/value"] else "（空）"}')
print(f'保存先：{_save_dir.replace("/content/drive/", "")}（今の起動と同じ場所）')

# ===== PyTorch の種類（ドライバが古い時は CUDA 12.6 版にする） =====
#   Forge Neo の既定は CUDA 13 版。CUDA 13 はドライバ 580 以上が必要。
_env = dict(os.environ, PYTHONUNBUFFERED='1', MPLBACKEND='Agg',
            VIRTUAL_ENV=VENV_DIR, PATH=f'{VENV_DIR}/bin:' + os.environ.get('PATH', ''))
for _k in ('UV_SYSTEM_PYTHON', 'PIP_USER', 'PYTHONPATH'):   # Colab本体へ入れさせる設定を外す
    _env.pop(_k, None)
try:
    _drv_major = int(_driver.split('.')[0])
except Exception:
    _drv_major = 0
if _drv_major < 580:
    _env['TORCH_COMMAND'] = ('pip install torch torchvision '
                             '--index-url https://download.pytorch.org/whl/cu126')
    print(f'ドライバ {_driver} のため、CUDA 12.6 版の PyTorch を使います')

# ===== タブ放置で切られないように（今の起動と同じ仕組み） =====
try:
    from IPython.display import Javascript, display
    display(Javascript('''
    (function(){
      if (window.__sdKeepAlive) clearInterval(window.__sdKeepAlive);
      window.__sdKeepAlive = setInterval(function(){
        document.dispatchEvent(new MouseEvent('mousemove', {bubbles: true,
          clientX: Math.floor(Math.random()*window.innerWidth),
          clientY: Math.floor(Math.random()*window.innerHeight)}));
      }, 60000);
    })();
    '''))
except Exception:
    pass

# ===== 起動（見張り付き） =====
#   ★2026-12-13：「止まらず動かし続ける」ための見張り。
#   ①本体が途中で落ちても自動で立ち上げ直す（メモリ不足で止められた時・画面の「再起動」を押した時も）
#   ②共有リンクが途中で切れたら、予備のリンクを作って出し直す（本体は動いているのに画面が開けなくなる）
#   ③止まった時に原因が分かるよう、5分ごとの記録に「最後に画像を保存してからの時間」も書く
_PROGRESS_RE = re.compile(r'\d+%\|')
_MAX_RESTART = 3
_AUTO_RESTART = bool(_opt('自動で立ち上げ直す', True))


class _Run:
    """1回の起動ぶんの状態。立ち上げ直した時に、前の回の見張りが今の回の表示を邪魔しないよう分けて持つ"""

    def __init__(self, n):
        self.n = n                       # 0＝最初の起動／1以上＝立ち上げ直した回数
        self.ready = threading.Event()   # 本体が起動した
        self.warm_done = threading.Event()   # モデルの読み込みが終わった
        self.url = None                  # いま使えるリンク
        self.link_shown = False
        self.lock = threading.Lock()
        self.port = 7860
        self.cf_proc = None              # 予備のリンク（Cloudflare）
        self.ended = False               # 本体が止まった（見張りはこれで終わる）


_CUR = [None]


def _alive(run):
    return _CUR[0] is run and not run.ended


def _reachable(url):
    """リンクが開けるか。つながらない・サーバー側のエラー（5xx）だけを「切れた」とみなす"""
    try:
        urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=20).read(1)
        return True
    except urllib.error.HTTPError as e:
        return e.code < 500
    except Exception:
        return False


_LINK_NOW = [None]   # ★2026-12-14：いま使えるリンク（5分ごとに画面の一番下へ出し直す）


def _show_share_link(run):
    """リンクは「モデルの読み込みが終わった後」に1回だけ出す"""
    with run.lock:
        if run.link_shown or not run.url or not run.warm_done.is_set() or not _alive(run):
            return
        run.link_shown = True
        _LINK_NOW[0] = run.url
    print('\n' + '=' * 54)
    print('  ★ Forge Neo はこちらから開いてください')
    print(f'  {run.url}')
    print('  モデルは読み込み済みなので、Generate を押すとすぐ作り始めます')
    if run.n > 0:
        print(f'  ※自動で立ち上げ直した（{run.n}回目）ので、前のリンクと画面は使えません。')
        print('    この新しいリンクを開いて、Generate を押し直してください')
    print('  ※このColabのタブは閉じないでください（閉じると切れることがあります）')
    print('=' * 54 + '\n', flush=True)
    _log(f'リンクが出ました（起動から {_fmt(time.time() - _T0)}）')


def _start_cf(run):
    """Cloudflare で予備のリンクを作って run.url にする。作れたら True"""
    _bin = '/content/cloudflared'
    if not os.path.exists(_bin):
        if sh(f'curl -sfL -o {_bin} https://github.com/cloudflare/cloudflared/releases/latest/download/'
              f'cloudflared-linux-amd64 && chmod +x {_bin}', quiet=True) != 0:
            return False
    _old = run.cf_proc
    if _old is not None and _old.poll() is None:
        try:
            _old.terminate()
        except Exception:
            pass
    try:
        _cp = subprocess.Popen([_bin, 'tunnel', '--no-autoupdate', '--url', f'http://127.0.0.1:{run.port}'],
                               text=True, bufsize=1, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except Exception:
        return False
    run.cf_proc = _cp
    _found = threading.Event()
    _box = []

    def _read():
        for _l in _cp.stdout:      # 最後まで読み捨てる（止めるとトンネルが止まる）
            _m = re.search(r'https://[a-z0-9-]+\.trycloudflare\.com', _l)
            if _m and not _box:
                _box.append(_m.group(0))
                _found.set()

    threading.Thread(target=_read, daemon=True).start()
    if not _found.wait(120):
        return False
    run.url = _box[0]
    return True


def _warmup(run):
    """★2026-12-09i：最初の Generate でモデルの読み込み（4〜5分）が始まり、画面が固まって見えた。
    起動したら先に小さい絵を1枚作ってモデルを読み込み、終わってからリンクを出す"""
    while not run.ready.wait(5):
        if not _alive(run):
            return
    # ★2026-12-11：「Running on local URL」が出た直後は、絵を作る入口（API）がまだ用意されていない
    #   （リンクを作った後に用意される）。すぐ送ると数秒で断られ、モデルを読まないままリンクを出していた。
    #   入口が返事をするまで待ってから送る（最大5分）
    for _i in range(100):
        if not _alive(run):
            return
        try:
            urllib.request.urlopen(f'http://127.0.0.1:{run.port}/sdapi/v1/samplers', timeout=10).read()
            break
        except Exception:
            time.sleep(3)
    print('[準備] モデルを読み込んでいます（4〜5分）。終わるとリンクが出ます…', flush=True)
    t = time.time()
    try:
        req = urllib.request.Request(
            f'http://127.0.0.1:{run.port}/sdapi/v1/txt2img',
            # ★2026-12-11：サンプラーを書かないと「Sampler not found」で数秒で断られ、
            #   モデルを読まないままリンクを出していた。サンプラーを書いて送る（モデルは設定で選んだもの）
            data=json.dumps({'prompt': 'test', 'width': 512, 'height': 512, 'steps': 1,
                             'sampler_name': 'Euler', 'scheduler': 'Automatic',
                             'enable_hr': False, 'save_images': False, 'send_images': False}).encode(),
            headers={'Content-Type': 'application/json'})
        urllib.request.urlopen(req, timeout=1800).read()
        print(f'[準備] モデルの読み込みが終わりました（{_fmt(time.time() - t)}）', flush=True)
        _log(f'モデルの読み込みが終わりました（{_fmt(time.time() - t)}）')
    except Exception as e:
        _detail = ''
        try:
            _detail = e.read().decode('utf-8', 'replace')[:300]   # 断られた理由（記録に残す）
        except Exception:
            pass
        print(f'[準備] 先読みに失敗しました（{e} {_detail}）。リンクは出すので、最初の1枚は時間がかかります', flush=True)
        _log(f'先読みに失敗：{e} {_detail}')
    run.warm_done.set()
    _show_share_link(run)


def _backup_tunnel(run):
    """★今の起動（setup.py）と同じ予備のリンク。gradio.live のリンクが出ないまま
    黙って待ち続けることがある（2026-12-04）。本体が起動して3分たっても出なければ、
    別のサービス（Cloudflare）で外から開ける道を作る"""
    while not run.ready.wait(5):
        if not _alive(run):
            return
    _deadline = time.time() + 180
    while time.time() < _deadline and _alive(run):
        if run.url:
            return
        time.sleep(5)
    if run.url or not _alive(run):
        return
    print('\n【注意】3分待っても gradio.live のリンクが出ないので、予備のリンクを作ります（1分ほど）…', flush=True)
    if _start_cf(run):
        _show_share_link(run)
    else:
        print('【注意】予備のリンクを作れませんでした。セルを止めて、もう一度▶を押してください', flush=True)


def _link_watch(run):
    """★2026-12-13：リンクを出した後も1分ごとに開けるか調べる。本体は動いているのに
    共有リンクだけ切れる（ブラウザ側は「止まった」ように見える）ことへの備え。
    3回続けて開けなかったら、Cloudflare の新しいリンクを作って出し直す"""
    while not run.ready.wait(5):
        if not _alive(run):
            return
    _bad = 0
    while _alive(run):
        time.sleep(60)
        if not _alive(run):
            return
        if not (run.link_shown and run.url):
            continue
        if _reachable(run.url):
            _bad = 0
            continue
        _bad += 1
        if _bad < 3:
            continue
        _bad = 0
        _log(f'共有リンクが開けなくなりました：{run.url}')
        print('\n【注意】共有リンクが開けなくなったので、新しいリンクを作ります（1分ほど）…', flush=True)
        if _start_cf(run) and _alive(run):
            _log(f'新しいリンクを作りました：{run.url}')
            _LINK_NOW[0] = run.url
            print('\n' + '=' * 54)
            print('  ★ リンクが切れたので、新しいリンクを作りました。こちらを開き直してください')
            print(f'  {run.url}')
            print('  ※画面を開き直して、続きの Generate を押してください')
            print('=' * 54 + '\n', flush=True)
        else:
            _log('新しいリンクを作れませんでした')
            print('【注意】新しいリンクを作れませんでした。1分後にもう一度試します', flush=True)


_n_saved = [0]
_last_saved = [time.time()]


def _save_watch():
    """★2026-12-09k：「ドライブに保存されていない」と言われた。作った絵がどこへ保存されたかを
    毎回1行出す（ドライブ以外＝Forge Neo の中に保存された時は、はっきり警告する）"""
    _seen = set()
    _dirs = list(dict.fromkeys([_save_dir, os.path.join(WEBUI_DIR, 'outputs'), os.path.join(FORGE_DIR, 'outputs')]))
    _t0 = time.time()
    while True:
        time.sleep(15)
        for d in _dirs:
            for root, _, files in os.walk(d):
                for fn in files:
                    fp = os.path.join(root, fn)
                    if fp in _seen or not fn.lower().endswith(('.png', '.jpg', '.jpeg', '.webp')):
                        continue
                    try:
                        if os.path.getmtime(fp) < _t0:
                            _seen.add(fp)
                            continue
                    except OSError:
                        continue
                    _seen.add(fp)
                    _n_saved[0] += 1
                    _last_saved[0] = time.time()
                    if fp.startswith('/content/drive/'):
                        print(f'[保存] ドライブに保存しました：{fp.replace("/content/drive/", "")}', flush=True)
                    else:
                        print(f'[保存]【注意】ドライブではなく Colab の中に保存されました（切断で消えます）：{fp}', flush=True)


threading.Thread(target=_save_watch, daemon=True).start()


_n_mem = [0]


def _mem_watch():
    """★2026-12-09f：止まった時に「メモリ不足だったか」を後から分かるよう、残りを記録する
    ★2026-12-13：ドライブの記録（5分に1回）に「最後に画像を保存してからの時間」も書く
    ★2026-12-14：「リンクがどれか探している」と言われた。30秒ごとの[メモリ]行が画面を埋め、
    リンクが上へ流れていた。画面へ出すのは「100MB以上動いた時」と「5分に1回」だけにし、
    5分に1回は開くリンクも一番下へ出し直す（ドライブの記録は今まで通り5分に1回）"""
    _last = [None, None]
    while True:
        time.sleep(30)
        try:
            ram = subprocess.run("free -m | awk '/Mem:/{print $3\"/\"$2}'", shell=True,
                                 capture_output=True, text=True).stdout.strip()
            gpu = subprocess.run('nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader,nounits',
                                 shell=True, capture_output=True, text=True).stdout.strip().replace(', ', '/')
            _n_mem[0] += 1
            _five = _n_mem[0] % 10 == 0
            try:
                _r = int(ram.split('/')[0])
                _g = int(gpu.split('/')[0])
            except Exception:
                _r = _g = None
            _moved = (_last[0] is None or _r is None
                      or abs(_r - _last[0]) >= 100 or abs(_g - _last[1]) >= 100)
            if _moved or _five:
                print(f'[メモリ] 本体 {ram} MB ／ GPU {gpu} MB', flush=True)
                _last[0], _last[1] = _r, _g
            if _five:
                if _LINK_NOW[0]:
                    print(f'★ 開くリンク（5分ごとに出し直しています）：{_LINK_NOW[0]}', flush=True)
                _since = int((time.time() - _last_saved[0]) // 60)
                _log(f'[メモリ] 本体 {ram} MB ／ GPU {gpu} MB ／ この起動で保存 {_n_saved[0]}枚'
                     f'（最後の保存から {_since}分）')
        except Exception:
            pass


threading.Thread(target=_mem_watch, daemon=True).start()

# ===== 起動 =====
print('[4/5] 部品を入れて起動しています（6〜10分。画面が止まって見えても待ってください）…')
_args = [
    # ★2026-12-09c：--uv をやめた。Colabでは uv が試験用の実行環境ではなく Colab 本体（/usr）へ
    #   部品を入れてしまい、試験用の環境に PyTorch が入らず「GPUを使えない」で止まった。
    #   試験用環境の python -m pip なら、必ず試験用環境に入る（少し遅いが確実）
    '--share', '--api',
    # ★2026-12-09f：画面から生成した1枚で、仕上げ（VAE）の直前に Colab ごと止まった（エラー表示なし）。
    #   仕上げを小分けにして、使うメモリを減らす（少し遅くなる）
    '--tiled-conv2d', '256',
    # ★2026-12-09h：2枚目で本体のメモリ（約13GB）を使い切り、Colabに止められた（終了コード -9・12484/12975MB）。
    #   Forge Neo は既定で、使い終わったモデルをGPUから本体のメモリへ移す。T4のGPUは15GBあり
    #   モデル（約7.4GB）が入りきるので、GPUに置いたままにして本体のメモリを使わせない
    '--highvram',
    '--ckpt-dirs', os.path.join(WEBUI_DIR, 'models', 'Stable-diffusion'),
    '--lora-dirs', os.path.join(WEBUI_DIR, 'models', 'Lora'),
    '--vae-dirs', os.path.join(WEBUI_DIR, 'models', 'VAE'),
    '--embeddings-dir', os.path.join(WEBUI_DIR, 'embeddings'),
]
_cmd = [VENV_PY, '-u', 'launch.py'] + _args


def _launch():
    p = subprocess.Popen(_cmd, cwd=FORGE_DIR, env=_env, text=True, bufsize=1,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    # 念のため：それでも「Enterを押して」と聞かれた時に止まらないよう、Enterを先に渡しておく
    try:
        p.stdin.write('\n' * 5)
        p.stdin.close()
    except Exception:
        pass
    return p


def _close_run(run):
    run.ended = True
    _cp = run.cf_proc
    if _cp is not None and _cp.poll() is None:
        try:
            _cp.terminate()
        except Exception:
            pass


_restarts = 0
_p = None
_run = None
try:
    while True:
        _run = _Run(_restarts)
        _CUR[0] = _run
        for _t in (_warmup, _backup_tunnel, _link_watch):
            threading.Thread(target=_t, args=(_run,), daemon=True).start()
        _p = _launch()
        _shown = False
        _lines = 0
        for _raw in _p.stdout:
            _line = _raw.split('\r')[-1] if '\r' in _raw else _raw
            if _PROGRESS_RE.search(_line):
                continue
            # gradio.live の生の行は出さない（読み込み前に開いて固まって見えるのを防ぐ。リンクは読み込み後に出す）
            if 'gradio.live' in _line:
                pass
            elif _lines < 3000 or re.search(r'(Error|Traceback|Exception|\[メモリ\]|\[保存\])', _line):
                print(_line, end='' if _line.endswith('\n') else '\n')
                _lines += 1
            if 'Running on local URL' in _line and not _run.ready.is_set():
                _m = re.search(r':(\d+)\s*$', _line.strip())
                if _m:
                    _run.port = int(_m.group(1))
                print(f'[5/5] 起動しました（ここまで {_fmt(time.time() - _T0)}）', flush=True)
                _log(f'本体が起動しました（{_fmt(time.time() - _T0)}）')
                _run.ready.set()
            if 'gradio.live' in _line and not _shown:
                _u = [w for w in _line.split() if 'gradio.live' in w]
                if _u:
                    _shown = True
                    _run.url = _u[0].rstrip(chr(34) + chr(39) + ",")
                    _show_share_link(_run)
        _rc = _p.wait()
        _up = _run.ready.is_set()
        _close_run(_run)
        _mem_hint = 'メモリ不足で止められた可能性が高いです。' if _rc in (-9, 137) else ''
        _log(f'Forge Neo が止まりました（終了コード {_rc}）{_mem_hint}'
             f'（この起動で保存 {_n_saved[0]}枚・最後の保存から {int((time.time() - _last_saved[0]) // 60)}分）')
        print('\n' + '=' * 54)
        if _up and _AUTO_RESTART and _restarts < _MAX_RESTART:
            _restarts += 1
            print(f'  【自動で立ち上げ直します（{_restarts}/{_MAX_RESTART}回目）】Forge Neo が止まりました（終了コード {_rc}）。{_mem_hint}')
            print('  1〜2分で新しいリンクが出ます。出たら、そのリンクを開いて Generate を押し直してください')
            print('=' * 54, flush=True)
            _log(f'自動で立ち上げ直します（{_restarts}/{_MAX_RESTART}回目）')
            time.sleep(5)
            continue
        if _up:
            print(f'  【停止】Forge Neo が止まりました（終了コード {_rc}）。{_mem_hint}')
            if _AUTO_RESTART:
                print(f'  自動の立ち上げ直しを{_MAX_RESTART}回行いましたが、また止まりました')
            print('  すぐ上の [メモリ] の行と、赤い文字があればその最後の数行を田口さんに送ってください')
        else:
            print('  【停止】起動しないまま終了しました')
            print('  上の赤い文字（エラー）の最後の数行を田口さんに送ってください')
        print('=' * 54)
        break
except BaseException:
    # セルを止めた時など：本体と予備のリンクを残さない（残すと、もう一度▶を押した時にぶつかる）
    if _run is not None:
        _close_run(_run)
    if _p is not None and _p.poll() is None:
        try:
            _p.terminate()
        except Exception:
            pass
    raise
