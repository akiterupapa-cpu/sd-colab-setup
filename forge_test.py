# ============================================================
# Forge Neo 試験起動（今の Stable Diffusion の起動とは別物・試験用）
#   目的：同じ T4 でも、Forge Neo に替えると速くなるかを測る
#   ・WebUI本体と実行環境は内蔵ディスク（/content）に入れる＝ドライブの今の環境には書き込まない
#   ・モデル・LoRA・VAE・embeddings はドライブの今の場所をそのまま読む（コピーしない）
#   ・生成した画像はドライブの今の保存先（outputs）に保存する
#   ・起動したら、今の既定の設定で2枚を自動で作り、1枚あたりの秒数を表示する
# 本体の正本: https://github.com/akiterupapa-cpu/sd-colab-setup （forge_test.py）
# ★IPythonのマジック（!・%）は書かない。python3 -m py_compile で検算できる状態を保つ
# ============================================================
import os, re, json, time, shutil, subprocess, threading, urllib.request

FORGE_TEST_VERSION = '2026-12-09l'
FORGE_REPO = 'https://github.com/Haoming02/sd-webui-forge-classic'
FORGE_COMMIT = '3e6168c3ccf13c5dd66efd31570ee3f4313f2eb4'   # 2026-12-06 の版で固定（中身の差し替えを防ぐ）
FORGE_DIR = '/content/forge-neo'
VENV_DIR = '/content/forge_venv'
WEBUI_DIR = '/content/drive/MyDrive/stable-diffusion-webui'   # 今の環境（読むだけ）
_T0 = time.time()

print('=' * 54)
print(f'  Forge Neo 試験起動　版：{FORGE_TEST_VERSION}')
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
    if name in globals():
        return globals()[name]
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
    raise SystemExit(f'【中断】今のモデルの置き場所が見つかりません：{WEBUI_DIR}/models/Stable-diffusion')

# ===== uv（部品を速く入れる道具）と Python 3.13 =====
#   Forge Neo は Python 3.13 前提。uv で 3.13 の実行環境を作る（無ければ uv が取ってくる）
print('[1/4] 実行環境を作っています…')
if sh('pip install -q uv') != 0 or not shutil.which('uv'):
    raise SystemExit('【中断】uv を入れられませんでした（上の赤い文字を田口さんに送ってください）')
if os.path.exists(VENV_DIR):
    shutil.rmtree(VENV_DIR)
if sh(f'uv venv "{VENV_DIR}" --python 3.13 --seed -q') != 0 or not os.path.exists(f'{VENV_DIR}/bin/python'):
    raise SystemExit('【中断】Python 3.13 の実行環境を作れませんでした（上の赤い文字を田口さんに送ってください）')
VENV_PY = f'{VENV_DIR}/bin/python'

# ===== Forge Neo 本体（内蔵ディスク・毎回取り直す） =====
print('[2/4] Forge Neo を取得しています…')
if os.path.exists(FORGE_DIR):
    shutil.rmtree(FORGE_DIR)
if sh(f'git clone -q --branch neo "{FORGE_REPO}" "{FORGE_DIR}"') != 0 \
        or sh(f'git -C "{FORGE_DIR}" checkout -q {FORGE_COMMIT}') != 0:
    raise SystemExit('【中断】Forge Neo を取得できませんでした（上の赤い文字を田口さんに送ってください）')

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
    _cfg[_k] = _v
_save_dir = _cfg.get('outdir_samples') or _cfg['outdir_txt2img_samples']
# ★2026-12-09g：画面の初期値をいつもの設定にする。
#   Forge Neo は「UIの種類（sd/xl/flux）」ごとの設定が、Steps・CFG・サイズ・サンプラーを上書きする。
#   いつものモデルは SDXL 系なので「xl」を選んだ状態にし、その xl の値をいつもの設定にする
_ckpt = _cfg.get('sd_model_checkpoint')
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
print('速くする機能：Spectrum をオン（Cache Window 10）')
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

# ===== 速さを測る（起動後に自動で2枚） =====
#   1枚目は準備（モデルの読み込み）込みなので参考。2枚目が本当の速さ。
#   今の起動（AUTOMATIC1111）では、同じ設定で1枚作ると画像の下に「Time taken」が出るので、それと比べる。
_ready = threading.Event()
_PAYLOAD = {
    'prompt': _opt('FIXED_PROMPT_PREFIX', '1girl, masterpiece, best quality'),
    'negative_prompt': _opt('FIXED_NEGATIVE', 'bad quality, worst quality'),
    'width': int(_opt('DEF_WIDTH', 832)), 'height': int(_opt('DEF_HEIGHT', 1216)),
    'steps': int(_opt('DEF_STEPS', 30)), 'cfg_scale': float(_opt('DEF_CFG', 3)),
    'sampler_name': _opt('DEF_SAMPLER', 'DPM++ 2M'),
    'enable_hr': bool(_opt('DEF_HIRES', True)), 'hr_upscaler': _opt('DEF_UPSCALER', 'Latent'),
    'hr_scale': float(_opt('DEF_UPSCALE_BY', 1.5)),
    'hr_second_pass_steps': int(_opt('DEF_HIRES_STEPS', 10)),
    'denoising_strength': float(_opt('DEF_DENOISE', 0.5)),
    # ★2026-12-09e：Forge Neo の窓口は、この2つを渡さないと Hires で落ちる／
    #   Hires の2回目だけ CFG=1（ネガティブ無視）になり今と条件が変わる
    'hr_additional_modules': ['Use same choices'],
    'hr_cfg': float(_opt('DEF_CFG', 3)),
    'seed': 12345, 'batch_size': 1, 'n_iter': 1,
    'save_images': False, 'send_images': False,
}


def _bench():
    _warm_done.wait()
    time.sleep(5)
    print(f'\n[速さ] 測っています（{_PAYLOAD["width"]}x{_PAYLOAD["height"]}・{_PAYLOAD["steps"]}ステップ'
          f'{"・Hires " + str(_PAYLOAD["hr_scale"]) + "倍" if _PAYLOAD["enable_hr"] else ""}）。'
          f'終わるまで画面では生成しないでください…', flush=True)
    times = []
    for i in range(2):
        t = time.time()
        try:
            req = urllib.request.Request(f'http://127.0.0.1:{_port[0]}/sdapi/v1/txt2img',
                                         data=json.dumps(_PAYLOAD).encode(),
                                         headers={'Content-Type': 'application/json'})
            urllib.request.urlopen(req, timeout=1800).read()
        except Exception as e:
            print(f'[速さ] {i + 1}枚目で失敗しました：{e}', flush=True)
            return
        times.append(time.time() - t)
        print(f'[速さ] {i + 1}枚目：{times[-1]:.1f}秒' + ('（準備込み・参考）' if i == 0 else ''), flush=True)
    print('=' * 54)
    print(f'[速さ] 結果：1枚あたり 約{times[1]:.0f}秒（{_gpu_name}・Forge Neo）')
    print('  今の起動で同じ設定の1枚の「Time taken」と比べてください')
    print('  測り終わったので、上のリンクから普通に使えます')
    print('=' * 54, flush=True)


# ★2026-12-09h：速さはもう測れた（T4で1枚約65秒）ので、自動の測定は既定でしない。
#   測定中に画面から生成すると2枚ぶんメモリを使い、止まる原因になるため
if bool(_opt('速さを測る', False)):
    threading.Thread(target=_bench, daemon=True).start()


_warm_done = threading.Event()
_share_url = [None]
_link_lock = threading.Lock()
_link_shown = [False]


def _show_share_link():
    """リンクは「モデルの読み込みが終わった後」に1回だけ出す"""
    with _link_lock:
        if _link_shown[0] or not _share_url[0] or not _warm_done.is_set():
            return
        _link_shown[0] = True
    print('\n' + '=' * 54)
    print('  ★ Forge Neo（試験）はこちらから開いてください')
    print(f'  {_share_url[0]}')
    print('  モデルは読み込み済みなので、Generate を押すとすぐ作り始めます')
    print('=' * 54 + '\n', flush=True)


def _warmup():
    """★2026-12-09i：最初の Generate でモデルの読み込み（4〜5分）が始まり、画面が固まって見えた。
    起動したら先に小さい絵を1枚作ってモデルを読み込み、終わってからリンクを出す"""
    _ready.wait()
    time.sleep(3)
    print('[準備] モデルを読み込んでいます（4〜5分）。終わるとリンクが出ます…', flush=True)
    t = time.time()
    try:
        req = urllib.request.Request(
            f'http://127.0.0.1:{_port[0]}/sdapi/v1/txt2img',
            data=json.dumps({'prompt': 'test', 'width': 512, 'height': 512, 'steps': 1,
                             'enable_hr': False, 'save_images': False, 'send_images': False}).encode(),
            headers={'Content-Type': 'application/json'})
        urllib.request.urlopen(req, timeout=1800).read()
        print(f'[準備] モデルの読み込みが終わりました（{_fmt(time.time() - t)}）', flush=True)
    except Exception as e:
        print(f'[準備] 先読みに失敗しました（{e}）。リンクは出すので、最初の1枚は時間がかかります', flush=True)
    _warm_done.set()
    _show_share_link()


threading.Thread(target=_warmup, daemon=True).start()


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
                    if fp.startswith('/content/drive/'):
                        print(f'[保存] ドライブに保存しました：{fp.replace("/content/drive/", "")}', flush=True)
                    else:
                        print(f'[保存]【注意】ドライブではなく Colab の中に保存されました（切断で消えます）：{fp}', flush=True)


threading.Thread(target=_save_watch, daemon=True).start()


def _mem_watch():
    """★2026-12-09f：止まった時に「メモリ不足だったか」を後から分かるよう、30秒ごとに残りを出す"""
    while True:
        time.sleep(30)
        try:
            ram = subprocess.run("free -m | awk '/Mem:/{print $3\"/\"$2}'", shell=True,
                                 capture_output=True, text=True).stdout.strip()
            gpu = subprocess.run('nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader,nounits',
                                 shell=True, capture_output=True, text=True).stdout.strip().replace(', ', '/')
            print(f'[メモリ] 本体 {ram} MB ／ GPU {gpu} MB', flush=True)
        except Exception:
            pass


threading.Thread(target=_mem_watch, daemon=True).start()

# ===== 起動 =====
print('[3/4] 部品を入れて起動しています（初回は5〜10分。画面が止まって見えても待ってください）…')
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
_p = subprocess.Popen(_cmd, cwd=FORGE_DIR, env=_env, text=True, bufsize=1,
                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
# 念のため：それでも「Enterを押して」と聞かれた時に止まらないよう、Enterを先に渡しておく
try:
    _p.stdin.write('\n' * 5)
    _p.stdin.close()
except Exception:
    pass
_PROGRESS_RE = re.compile(r'\d+%\|')
_port = [7860]
_shown = False
_lines = 0
for _raw in _p.stdout:
    _line = _raw.split('\r')[-1] if '\r' in _raw else _raw
    if _PROGRESS_RE.search(_line):
        continue
    # gradio.live の生の行は出さない（読み込み前に開いて固まって見えるのを防ぐ。リンクは読み込み後に出す）
    if 'gradio.live' in _line:
        pass
    elif _lines < 3000 or re.search(r'(Error|Traceback|Exception)', _line):
        print(_line, end='' if _line.endswith('\n') else '\n')
        _lines += 1
    if 'Running on local URL' in _line and not _ready.is_set():
        _m = re.search(r':(\d+)\s*$', _line.strip())
        if _m:
            _port[0] = int(_m.group(1))
        print(f'[4/4] 起動しました（ここまで {_fmt(time.time() - _T0)}）', flush=True)
        _ready.set()
    if 'gradio.live' in _line and not _shown:
        _u = [w for w in _line.split() if 'gradio.live' in w]
        if _u:
            _shown = True
            _share_url[0] = _u[0].rstrip(chr(34) + chr(39) + ",")
            _show_share_link()
_rc = _p.wait()
if _ready.is_set():
    print(f'\n⚠️ Forge Neo が止まりました（終了コード {_rc}）。'
          + ('メモリ不足で止められた可能性が高いです。' if _rc in (-9, 137) else '')
          + 'すぐ上の [メモリ] の行と、赤い文字があればその最後の数行を田口さんに送ってください。')
if not _ready.is_set():
    print('\n⚠️ 起動しないまま終了しました。上の赤い文字（エラー）の最後の数行を田口さんに送ってください。')
