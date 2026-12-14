# ============================================================
# Stable Diffusion WebUI (Colab) セットアップ本体
#
# ★正本。ここを直せば、全員が次回の起動から自動で最新になる。
#   生徒さんのノートブックを貼り替える必要はない。
#
# 置き場所: https://github.com/akiterupapa-cpu/sd-colab-setup
# 呼び出し元: ノートブックの1セル目（notebook_cell.py 参照）
# ============================================================
SETUP_VERSION = '2026-12-14a'

import os, re, shutil, threading, json, subprocess, time

_T0 = time.time()   # ★区切りごとの所要時間を出すための起点（2026-12-05a）

# ★これを消してはいけない（2026-08-19c で復活させた）
#   Colab は MPLBACKEND に 'module://matplotlib_inline.backend_inline' を入れており、
#   これがそのまま venv 側の python に引き継がれると、matplotlib が
#   「そんなバックエンドは無い」と ValueError を投げて launch.py が起動前に死ぬ。
#   元のコードに最初から入っていた1行を、整理のつもりで削ったのが原因だった。
import matplotlib
matplotlib.use('Agg')
os.environ['MPLBACKEND'] = 'Agg'

from google.colab import drive, runtime

print('=' * 54)
print(f'  Stable Diffusion セットアップ　版：{SETUP_VERSION}')
print('=' * 54)


def _opt(name, default):
    """ノートブック側で設定された値を読む。無ければ既定値を使う。
    ★古いノートブックから呼ばれても落ちないように、必ず既定値を持たせること。"""
    return globals().get(name, default)


def sh(cmd, cwd=None, quiet=False):
    """シェルコマンドを実行し、出力をそのまま画面に流す。
    ノートブックの「!コマンド」の代わり（この本体は普通のPythonとして書く）。"""
    # ★PYTHONUNBUFFERED を必ず付ける。パイプで受けると子プロセス側が
    #   出力をブロックバッファリングし、画面に何も出てこなくなる（2026-08-19b で修正）
    p = subprocess.Popen(cmd, shell=True, cwd=cwd, text=True, bufsize=1,
                         env=dict(os.environ, PYTHONUNBUFFERED='1'),
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    for line in p.stdout:
        if not quiet:
            print(line, end='')
    p.wait()
    return p.returncode



def _count_new_images(since):
    """この起動（since 以降）に保存された画像の枚数。数えられない時は None。
    ★保存先は人によって設定で変えている（2026-07-06：既定の場所だと思い込んで空振りした）。
      config.json の outdir_txt2img_samples を先に見て、無ければ既定の場所を見る。
      日付ごとのフォルダがある時は、いちばん新しいフォルダだけ見る（ドライブを全部なめると重い）。"""
    base = os.path.join(WEBUI_DIR, 'outputs', 'txt2img-images')
    try:
        with open(os.path.join(WEBUI_DIR, 'config.json'), encoding='utf-8') as _cf:
            _o = (json.load(_cf).get('outdir_txt2img_samples') or '').strip()
        if _o:
            base = _o if os.path.isabs(_o) else os.path.join(WEBUI_DIR, _o)
    except Exception:
        pass
    if not os.path.isdir(base):
        return None
    dirs = [base]
    subs = sorted(e.name for e in os.scandir(base) if e.is_dir())
    if subs:
        dirs.append(os.path.join(base, subs[-1]))
    n = 0
    for d in dirs:
        for e in os.scandir(d):
            if e.is_file() and e.name.lower().endswith(('.png', '.jpg', '.jpeg', '.webp')) \
                    and e.stat().st_mtime >= since:
                n += 1
    return n


def _start_resource_watch(interval=60):
    """60秒ごとに RAM・ローカルディスク・ドライブの生死を1行で出す。

    ★目的は「落ちた瞬間に何が限界だったか」を出力に残すこと。
      切れたあともColabのセルに最後の1行が残るので、それだけで死因が分かる。
      読むだけ・出すだけで、動作には一切影響しない。
    """
    _t0 = time.time()

    def _loop():
        _tick = 0
        while True:
            try:
                mem = {}
                with open('/proc/meminfo') as f:
                    for ln in f:
                        k, _, v = ln.partition(':')
                        mem[k] = int(v.strip().split()[0])
                total = mem.get('MemTotal', 0) / 1048576
                avail = mem.get('MemAvailable', 0) / 1048576
                used = total - avail
                pct = (used / total * 100) if total else 0
                st = os.statvfs('/content')
                local_free = st.f_bavail * st.f_frsize / (1024 ** 3)
                try:
                    os.listdir('/content/drive/MyDrive')
                    drive = 'OK'
                except OSError as e:
                    drive = f'切断({e.errno})'
                warn = '  ⚠️メモリ逼迫' if pct >= 85 else ''
                # ★経過時間を出す。毎回だいたい同じ時間で切れるならColab側の時間切り、
                #   バラバラならブラウザ側の偶発的な切断と判別できる（2026-08-27a）
                el = int(time.time() - _t0)
                elapsed = f'{el // 3600}時間{el % 3600 // 60:02d}分' if el >= 3600 else f'{el // 60}分'
                # ★2026-12-07a：この起動で作った画像の枚数も残す。止まった時に
                #   「何枚目で・起動から何分で」止まったかが記録だけで分かる。
                imgs = ''
                try:
                    _n = _count_new_images(_t0)
                    if _n is not None:
                        imgs = f'  この起動で画像{_n}枚'
                except Exception:
                    pass
                line = (f'起動から{elapsed}{imgs}  RAM {used:.1f}/{total:.1f}GB({pct:.0f}%)  '
                        f'ローカル空き {local_free:.1f}GB  ドライブ {drive}{warn}')
                print(f'[監視] {line}', flush=True)
                # ★2026-12-14：[監視]行で開くリンクが上へ流れ「どれを開くか探す」と言われた。5回に1回、一番下へ出し直す
                _tick += 1
                _cu = globals().get('_cur_url')
                if _tick % 5 == 0 and _cu and _cu[0]:
                    print(f'★ 開くリンク（定期的に出し直しています）：{_cu[0]}', flush=True)
                # ★ドライブにも残す。セッションが死ぬと画面の出力ごと消えてしまい、
                #   「何分で・どういう状態で落ちたか」が分からなくなるため（2026-08-27b）
                try:
                    jst = time.strftime('%m/%d %H:%M', time.gmtime(time.time() + 9 * 3600))
                    with open(SESSION_LOG, 'a', encoding='utf-8') as _lf:
                        _lf.write(f'{jst}  {line}\n')
                except Exception:
                    pass
            except Exception:
                pass
            time.sleep(interval)

    prev = globals().get('_res_watch')
    if prev is None or not prev.is_alive():
        t = threading.Thread(target=_loop, daemon=True)
        t.start()
        globals()['_res_watch'] = t
        print('✅ 監視を開始しました（60秒ごとに [監視] の行が出ます）')


WEBUI_DIR = '/content/drive/MyDrive/stable-diffusion-webui'
os.environ['GIT_TERMINAL_PROMPT'] = '0'   # gitが認証待ちで固まるのを防ぐ（git実行より前に置く）

# ===== GPU確認 =====
# ★★ここで runtime.unassign()＝ランタイム切断 を呼ぶ。条件を広げてはいけない。
#   2026-08-24b：「終了コードが0以外なら切る」に書き換えていたため、
#   nvidia-smi が一時的に失敗しただけ（NVMLエラー等・GPUは正常）でも切断してしまい、
#   「何もしていないのに勝手に切れる」状態になっていた。
#   元のコードと同じ「コマンドが存在しないときだけ」に戻した。
#   ★誤判定で切るのは、続行して失敗するより害が大きい。迷ったら切らない側に倒す。
_gpu = subprocess.run('nvidia-smi', shell=True, capture_output=True, text=True)
_gpu_out = (_gpu.stdout or '') + (_gpu.stderr or '')
if 'not found' in _gpu_out or 'No such file' in _gpu_out:
    print('GPUが設定されていないので、設定を確認してください')
    print('「ランタイム」→「ランタイムのタイプを変更」→ GPU を選んでください')
    runtime.unassign()
elif _gpu.returncode != 0:
    # 切らない。警告だけ出して続行する
    _first = _gpu_out.strip().splitlines()[0] if _gpu_out.strip() else '（出力なし）'
    print(f'⚠️ nvidia-smi が一時的に応答しませんでした（{_first}）')
    print('   GPU自体は使える可能性が高いので、このまま続行します')

# ★GPUの種類を出す（2026-12-05a）
#   ノートブックで L4 を選んでいても、空きが無い・コンピューティングユニットが
#   無い等で T4 につながることがある。コードからGPUは変えられないので、
#   最初に種類を見せ、T4 なら変え方を出す（止めはしない＝T4でも生成はできる）。
try:
    _gname = subprocess.run('nvidia-smi --query-gpu=name --format=csv,noheader',
                            shell=True, capture_output=True, text=True, timeout=30).stdout.strip()
except Exception:
    _gname = ''
if _gname:
    print(f'GPU：{_gname}')
    if 'L4' in _gname or 'A100' in _gname:
        # ★2026-12-07a 対策2：コンピューティングユニット（Colabの残高）が0になると
        #   その場で止まる。残高はコードから読めないので、長く回す前に見てもらう。
        print('-' * 54)
        print('  長時間（数百枚など）回す前に、Colab画面右上の')
        print('  「コンピューティングユニット」の残りを確認してください。')
        print('  L4はT4より残りの減りが速く、0になるとその場で止まります。')
        print('-' * 54)
    # ★2026-12-09a：「T4なら止める」（ノートブックのチェック・既定OFF）
    #   GPUの種類はColabが決めるのでコードからL4は選べない。できるのは
    #   T4だった時に、ドライブ接続やインストールに進まずすぐ止めて
    #   ランタイムを返すこと（T4で何十分もセットアップして無駄にしない）。
    #   条件は「名前にT4を含む時だけ」。L4/A100/G4など他の名前では止めない。
    if 'T4' in _gname and bool(_opt('T4なら止める', False)):
        print('-' * 54)
        print('  T4 につながったので、ここで止めます（「T4なら止める」がON）')
        print('  L4 か A100 につなぎ直すには：')
        print('   1. 「ランタイム」→「ランタイムのタイプを変更」で L4（だめなら A100）を選んで保存')
        print('   2. このセルの左の▶をもう一度押す')
        print('  何度やっても T4 になる時は、L4 の空きが無いか、')
        print('  コンピューティングユニットが残っていません（Colabの画面右上で確認）')
        print('  L4 がだめな時は A100 を選んで試してください（A100 は残高の減りがさらに速い）')
        print('  T4 のまま使うなら、T4用のセル（Forge Neo）を持っている人はそちらが速いです')
        print('-' * 54)
        runtime.unassign()
        raise SystemExit('T4のため停止しました（上の説明を見てください）')
    if 'T4' in _gname:
        print('-' * 54)
        print('  ⚠️ いまは T4 で起動しています（L4 より遅く、落ちやすい）')
        print('  L4 にするには：')
        print('   1. 「ランタイム」→「ランタイムのタイプを変更」→ L4 → 保存')
        print('   2. このセルをもう一度実行')
        print('  ※L4 を選んでいても T4 になる時は、L4 の空きが無いか、')
        print('    コンピューティングユニットが残っていません（Colabの画面右上で確認）')
        print('  このまま T4 で続けても使えます')
        print('  ※T4用のセル（Forge Neo）を持っている人は、T4ではそちらが約2割速いです')
        print('-' * 54)

# ===== ドライブのマウント =====
try:
    drive.mount('/content/drive')          # マウント済みなら何もしない
    os.listdir('/content/drive/MyDrive')   # ★本当に読めるか実際に確かめる
except Exception as e:
    # ★2026-12-09a：Colabは、ドライブの許可をセル左の▶で実行した時にしか出さない。
    #   メニューの「すべてのセルを実行」だと許可が出ず
    #   「credential propagation was unsuccessful」で落ちる（12-09 田口さんの画面で確認）。
    _hint = ''
    if 'credential propagation' in str(e):
        _hint = ('  ★まず：メニューの「すべてのセルを実行」ではなく、\n'
                 '    このセルの左の▶を押して実行してください（ドライブの許可はこの時だけ出ます）\n'
                 '  それでも同じ時だけ、下の手順へ\n')
    raise SystemExit(
        f'\n【中断】Googleドライブにアクセスできません（{e}）\n'
        + _hint +
        '  1. メニューの「ランタイム」→「ランタイムを接続解除して削除」\n'
        '     ※「再起動」では直りません。必ず「削除」を選んでください\n'
        '  2. つなぎ直して、このセルをもう一度実行してください\n'
    )

# ドライブの空き容量（不足していると書き込みに失敗してマウントごと落ちる）
try:
    _s = os.statvfs('/content/drive/MyDrive')
    _free_gb = _s.f_bavail * _s.f_frsize / (1024 ** 3)
    print(f'ドライブの空き容量：約 {_free_gb:.1f} GB')
    if _free_gb < 3:
        print('⚠️ 空き容量が少なすぎます。3GB以上空けてから実行してください')
except Exception:
    pass

# ===== 前回のセッションがどう終わったかを表示 =====
# ★落ちたときの記録が画面から消えても、ここに残る
SESSION_LOG = os.path.join(WEBUI_DIR, '_session_log.txt')
try:
    with open(SESSION_LOG, encoding='utf-8') as _lf:
        _prev = [l for l in _lf.read().splitlines() if l.strip()]
    if _prev:
        print('-' * 54)
        print('  前回のセッションの最後の記録（ここで落ちました）')
        for _l in _prev[-2:]:
            print(f'  {_l}')
        print('-' * 54)
except Exception:
    pass
try:
    _jst = time.strftime('%m/%d %H:%M', time.gmtime(time.time() + 9 * 3600))
    with open(SESSION_LOG, 'a', encoding='utf-8') as _lf:
        _lf.write(f'===== {_jst} 起動 (版 {SETUP_VERSION}) GPU {_gname or "不明"} =====\n')
except Exception:
    pass

# ===== WebUI本体 =====
os.chdir('/content/drive/MyDrive')
if not os.path.exists('stable-diffusion-webui'):
    print('WebUI本体を取得しています…')
    sh('git clone -q https://github.com/bmxrebot0619-sys/stable-diffusion-webui')

# ============================================================
# ★2026-08-19 修正の中心
#   repositories フォルダをドライブから内蔵ディスクへ逃がす。
#   ・中身は起動時に自動で作り直されるので、ドライブに置く必要がない
#   ・ここが壊れると Bus error でドライブのマウントごと落ちる
#   ・内蔵ディスクなら毎回まっさらなので、壊れたまま残ることがない
#   （旧版にあった repositories/generative-models での「git stash」は削除。
#     後続の git pull が無く、何の役にも立たないまま壊れたファイルを踏むだけの行だった）
# ============================================================
def can_symlink_here(base):
    """このドライブでシンボリックリンクが作れるか、壊さずに試す。
    ★Googleドライブは対応していないことがある（OSError: [Errno 95] Operation not supported）。
      2026-08-24a：ここで落ちて起動できない報告があったため、
      「作れる前提」をやめて、作れないなら黙ってドライブ上のまま進める形にした。"""
    probe = os.path.join(base, '.symlink_probe')
    try:
        if os.path.islink(probe) or os.path.exists(probe):
            os.unlink(probe)
        os.symlink('/content', probe)
        os.unlink(probe)
        return True
    except OSError:
        try:
            if os.path.islink(probe):
                os.unlink(probe)
        except OSError:
            pass
        return False


REPOS_LOCAL = '/content/repositories'
REPOS_LINK = os.path.join(WEBUI_DIR, 'repositories')
SYMLINK_OK = can_symlink_here(WEBUI_DIR)

if SYMLINK_OK:
    # ★作れると確認できたときだけ、片付けてから切り替える。
    #   確認せずに消すと「消したのにリンクが張れない」最悪の状態になる
    os.makedirs(REPOS_LOCAL, exist_ok=True)
    if os.path.islink(REPOS_LINK):
        os.unlink(REPOS_LINK)
    elif os.path.isdir(REPOS_LINK):
        print('ドライブ上の repositories を片付けています（起動時に自動で作り直されます）…')
        shutil.rmtree(REPOS_LINK, ignore_errors=True)
        sh(f'rm -rf "{REPOS_LINK}"', quiet=True)
    try:
        os.symlink(REPOS_LOCAL, REPOS_LINK)
        print('✅ repositories を内蔵ディスクに切り替えました')
    except OSError as _e:
        os.makedirs(REPOS_LINK, exist_ok=True)
        print(f'ℹ️ repositories はドライブ上のまま使います（{_e.strerror}）')
else:
    # ドライブ上のまま。元のコードと同じ状態で、これで長く問題なく動いていた。
    # 本来の不具合（毎回走る git stash）は削除済みなので、ここは無くても直っている
    os.makedirs(REPOS_LINK, exist_ok=True)
    print('ℹ️ repositories はドライブ上のまま使います（このドライブはリンク非対応）')

# ===== 拡張機能の置き場所 =====
EXT_LINK = os.path.join(WEBUI_DIR, 'extensions')              # WebUIが見る場所
EXT_ONDRIVE = os.path.join(WEBUI_DIR, 'extensions_on_drive')  # 退避先（絶対に消さない）
EXT_LOCAL = '/content/extensions'
use_local_ext = str(_opt('拡張機能の置き場所', 'ドライブ（おすすめ）')).startswith('ローカル')
if use_local_ext and not SYMLINK_OK:
    # リンクが作れないドライブでは切り替えられない。退避だけして戻れなくなるのを防ぐ
    print('⚠️ このドライブはリンク非対応のため、拡張機能はドライブのまま使います')
    use_local_ext = False

if use_local_ext:
    os.makedirs(EXT_LOCAL, exist_ok=True)
    if os.path.isdir(EXT_LINK) and not os.path.islink(EXT_LINK):
        if os.path.exists(EXT_ONDRIVE):
            print('⚠️ 退避先がすでにあります。ドライブ側はそのまま残します')
        else:
            os.rename(EXT_LINK, EXT_ONDRIVE)
            print('ドライブの extensions を extensions_on_drive に退避しました（消していません）')
    if os.path.isdir(EXT_LINK) and not os.path.islink(EXT_LINK):
        print('⚠️ 切り替えできませんでした。ドライブのまま続行します')
    else:
        if os.path.islink(EXT_LINK):
            os.unlink(EXT_LINK)
        os.symlink(EXT_LOCAL, EXT_LINK)
        print('✅ 拡張機能を内蔵ディスクに切り替えました（毎回入れ直します）')
else:
    if os.path.islink(EXT_LINK):
        os.unlink(EXT_LINK)
    if not os.path.exists(EXT_LINK) and os.path.isdir(EXT_ONDRIVE):
        os.rename(EXT_ONDRIVE, EXT_LINK)
        print('退避していた拡張機能をドライブに戻しました')
    os.makedirs(EXT_LINK, exist_ok=True)

# ===== 拡張機能（無い物だけ入れる） =====
os.chdir(EXT_LINK)
exts = [
    "Bing-su/adetailer",
    "zixaphir/Stable-Diffusion-Webui-Civitai-Helper",
    "adieyal/sd-dynamic-prompts",
    "Mikubill/sd-webui-controlnet",
    "AI-Creators-Society/stable-diffusion-webui-localization-ja_JP",
    "AlUlkesh/stable-diffusion-webui-images-browser",
    "sugarkwork/mozaikukun",
    "picobyte/stable-diffusion-webui-wd14-tagger",
    "blue-pen5805/sdweb-easy-prompt-selector",
]
for ext in exts:
    ext_name = ext.split('/')[-1]
    if not os.path.exists(ext_name):
        print(f'拡張機能を入れています: {ext_name}')
        sh(f'git clone -q https://github.com/{ext}')

# sd-dynamic-promptsのファイルが壊れている場合は再クローン
if not os.path.exists('sd-dynamic-prompts/scripts/dynamic_prompting.py'):
    sh('rm -rf sd-dynamic-prompts', quiet=True)
    sh('git clone -q https://github.com/adieyal/sd-dynamic-prompts')

sh(f'rm -f "{EXT_LINK}/mozaikukun/install.py"', quiet=True)

# ===== Python 3.10 環境 =====
print('Python 3.10 を用意しています…')
sh('rm -f /etc/apt/sources.list.d/*ubuntugis* /etc/apt/sources.list.d/*graphics-drivers* '
   '/etc/apt/sources.list.d/*deadsnakes*', quiet=True)
sh('apt update -y -qq', quiet=True)
sh('apt install python3.10-venv python3.10-dev -y --fix-missing', quiet=True)

def _py310_ok(path):
    """その python3.10 が実際に動き、venv を作れるかを確かめる（あるだけでは信用しない）。"""
    if not path:
        return False
    return subprocess.run([path, '-c', 'import venv, ensurepip'],
                          capture_output=True).returncode == 0


# ★2026-10-22変更：apt で python3.10 を入れる道は、Colab（Ubuntu 24.04）側の
#   パッケージ事情で壊れることがある。09-10は「標準に無い」→deadsnakes PPAで逃げたが、
#   10-22は deadsnakes でも「python3.10-minimal が入らない（unmet dependencies）」で止まった。
#   apt に頼り続ける限り Colab 側の変化のたびに止まるため、
#   apt で駄目なら uv（Python配布ツール）で apt を使わない単体の python3.10 を取ってくる。
#   WebUI本体がPython3.10前提のため、3.12へ乗り換える方向にはしない。
PY310 = shutil.which('python3.10')
_py_diag = ''
if _py310_ok(PY310):
    sh(f'curl -sS https://bootstrap.pypa.io/get-pip.py | "{PY310}"', quiet=True)
else:
    print('  標準の方法で python3.10 を用意できなかったため、配布版の python3.10 を取得します…')
    sh('pip install -q -U uv', quiet=True)
    _uv_env = dict(os.environ, UV_PYTHON_PREFERENCE='only-managed')
    _r = subprocess.run('uv python install 3.10', shell=True, capture_output=True, text=True, env=_uv_env)
    _f = subprocess.run('uv python find 3.10', shell=True, capture_output=True, text=True, env=_uv_env)
    PY310 = (_f.stdout or '').strip().splitlines()[-1] if (_f.stdout or '').strip() else None
    _py_diag = ((_r.stdout or '') + (_r.stderr or '') + (_f.stderr or '')).strip()

# ★2026-09-10a追加：ここが失敗しても quiet=True で握りつぶされ、
#   ずっと後段の「/content/venv/bin/python: not found」としてしか症状に出ず、
#   本当の原因が見えなかった。python3.10 が実際に動くか確かめ、駄目なら本当のエラーを出して止める。
if not _py310_ok(PY310):
    print('\n' + '=' * 54)
    print('  ⚠️ python3.10 の用意に失敗しました（apt・配布版の両方で失敗）')
    print('=' * 54)
    print(_py_diag[-3000:] or '（エラー出力なし）')
    raise SystemExit(
        '\n【中断】python3.10 の用意に失敗しました。\n'
        '  上に出ている赤い文字（エラー内容）の最後の数行を田口さんに送ってください。\n'
    )
print(f'  python3.10：{PY310}')

# ===== 自動切断タイマー =====
_cut_map = {"無制限": -1, "1時間": 3600, "2時間": 7200, "3時間": 10800,
            "4時間": 14400, "6時間": 21600, "8時間": 28800}
_cut_label = str(_opt('自動切断', '無制限'))
cut_time = _cut_map.get(_cut_label, -1)

# セルを何度実行してもタイマーが増えないよう、前のタイマーを止めてから張り直す
_prev = globals().get('_auto_cut_timer')
if _prev is not None:
    try:
        _prev.cancel()
    except Exception:
        pass
_auto_cut_timer = None
if cut_time != -1:
    _auto_cut_timer = threading.Timer(cut_time, runtime.unassign)
    _auto_cut_timer.daemon = True
    _auto_cut_timer.start()
    print(f'自動切断：{_cut_label}後にランタイムを切断します')

# ===== タブ操作の自動維持（任意・既定OFF） =====
# ★背景（2026-09-17）：生成は別タブ（gradio.liveのリンク）で行うため、
#   このColabノートブックのタブ自体は誰にも触られないまま放置される。
#   GPUは正常に動いていても、Colab側は「操作されていないタブ」とみなして
#   セッションを切ることがある（RAM・ディスクは正常なまま突然切れる、という報告と一致）。
#   ここでは無害なマウス移動イベントを定期的に流すだけで、実際のボタン操作は一切しない。
# ★既定は False。既存・今後のノートブックを問わず、明示的にONにした人だけに効かせる
#   （公開リポジトリ＝全員のGoogleアカウントで動くため、無断で有効化しない）。
# ★2026-12-07a：既定ONに変更。配ったノートブックには「タブ操作を自動維持 = False」が
#   書いてあるため、その古い項目は見ない（Falseは配布時の初期値で、本人が選んだ値ではない）。
#   コンサル生がL4で500枚の予定が240枚で止まった件（12-06）の対策1。
#   止めたい人だけノートブックに「タブ維持を止める = True」を書く。
if not bool(_opt('タブ維持を止める', False)):
    try:
        from IPython.display import Javascript, display
        display(Javascript('''
        (function(){
          if (window.__sdKeepAlive) clearInterval(window.__sdKeepAlive);
          window.__sdKeepAlive = setInterval(function(){
            document.dispatchEvent(new MouseEvent('mousemove', {
              bubbles: true,
              clientX: Math.floor(Math.random() * window.innerWidth),
              clientY: Math.floor(Math.random() * window.innerHeight),
            }));
          }, 60000);
        })();
        '''))
        print('✅ タブ操作の自動維持を開始しました（生成を別タブでしていても、Colabに「放置」と見なされにくくなります）')
        print('   ※このColabのタブは閉じないでください（閉じると維持も止まります）')
    except Exception as _e:
        print(f'⚠️ タブ操作の自動維持を開始できませんでした（続行します）: {_e}')

os.environ["STABLE_DIFFUSION_REPO"] = "https://github.com/Kantyadoram/stable-diffusion-stability-ai.git"
os.environ["STABLE_DIFFUSION_COMMIT_HASH"] = "7435a5be1050962a936a4ef624b43814ee8824a8"

print("セットアップ完了")

# ===== 実行環境（venv）を作る =====
if not os.path.exists(WEBUI_DIR):
    raise SystemExit('エラー: stable-diffusion-webuiフォルダが見つかりません')

os.chdir(WEBUI_DIR)
if os.path.exists('/content/venv'):
    shutil.rmtree('/content/venv')

print("環境を構築中...（3〜5分かかります。画面が止まって見えても待ってください）")
sh(f'"{PY310}" -m venv /content/venv', quiet=True)
VENV_PYTHON = "/content/venv/bin/python"
VENV_PIP = "/content/venv/bin/pip"

# ★2026-09-10追加：venv作成の失敗も検知せず、後続がいきなり
#   「/content/venv/bin/python: not found」で落ちて原因が分からなかった。
#   ここで実際にできているか確かめ、無ければ本当のエラーを出して止める。
if not os.path.exists(VENV_PYTHON):
    print('\n' + '=' * 54)
    print('  ⚠️ Python実行環境(venv)の作成に失敗しました')
    print('=' * 54)
    _diag = subprocess.run(f'"{PY310}" -m venv /content/venv', shell=True, capture_output=True, text=True)
    print(((_diag.stdout or '') + (_diag.stderr or '')).strip() or '（エラー出力なし）')
    raise SystemExit(
        '\n【中断】venv の作成に失敗しました。\n'
        '  上に出ている赤い文字（エラー内容）の最後の数行を田口さんに送ってください。\n'
    )

for _cmd in [
    f'{VENV_PYTHON} -m pip install -q "pip==23.3.1" setuptools wheel',
    f'{VENV_PIP} install -q -r requirements_versions.txt',
    f'{VENV_PIP} install -q git+https://github.com/openai/CLIP.git --no-build-isolation',
    f'{VENV_PIP} install -q "fastapi==0.94.0" "pydantic<2.0.0" "typing-extensions>=4.5.0" '
    f'"protobuf==3.20.3" pytorch-lightning==1.9.4 '
    f'"dynamicprompts[attentiongrabber,magicprompt]~=0.31.0" "send2trash~=1.8"',
    f'{VENV_PIP} install -q rich ultralytics controlnet_aux',
    f'{VENV_PIP} install -q "Pillow==10.4.0" "numpy==1.26.4" "urllib3<2.0.0"',
    f'{VENV_PIP} install -q "opencv-python-headless==4.10.0.84" --force-reinstall --no-deps',
]:
    sh(_cmd + ' 2>/dev/null', quiet=True)

# ===== 常用設定をUIの初期値に焼き込む =====
# 値はノートブック側のプルダウン・入力欄から受け取る（この本体には書かない）
_uicfg_path = os.path.join(WEBUI_DIR, 'ui-config.json')
try:
    with open(_uicfg_path, encoding="utf-8") as _f:
        _ui = json.load(_f)
    _updates = {
        "txt2img/Prompt/value": _opt('FIXED_PROMPT_PREFIX', ''),
        "txt2img/Negative prompt/value": _opt('FIXED_NEGATIVE', ''),
        "txt2img/Width/value": _opt('DEF_WIDTH', 832),
        "txt2img/Height/value": _opt('DEF_HEIGHT', 1216),
        "txt2img/CFG Scale/value": _opt('DEF_CFG', 3),
        "customscript/sampler.py/txt2img/Sampling steps/value": _opt('DEF_STEPS', 30),
        "customscript/sampler.py/txt2img/Sampling method/value": _opt('DEF_SAMPLER', 'DPM++ 2M'),
        "txt2img/Hires. fix/value": _opt('DEF_HIRES', True),
        "txt2img/Upscaler/value": _opt('DEF_UPSCALER', 'Latent'),
        "txt2img/Upscale by/value": _opt('DEF_UPSCALE_BY', 1.5),
        "txt2img/Hires steps/value": _opt('DEF_HIRES_STEPS', 10),
        "txt2img/Denoising strength/value": _opt('DEF_DENOISE', 0.5),
        # ★2026-12-07a 対策3：「Batch count」の上限を100→1000に広げる。
        #   500枚を「Generate forever」（ブラウザがボタンを押し続ける機能）で回すと、
        #   PCのスリープ・リンク切れで止まる。Batch count なら1回押すだけで、
        #   生成はColab側で続く（画像は1枚ごとにドライブへ保存される）。
        "txt2img/Batch count/maximum": 1000,
    }
    for _k, _v in _updates.items():
        if _k in _ui:  # 既存のキーだけ更新（存在しないキーは触らない＝安全）
            _ui[_k] = _v
    with open(_uicfg_path, "w", encoding="utf-8") as _f:
        json.dump(_ui, _f, ensure_ascii=False, indent=4)
    print("✅ UIの初期値を常用設定に更新しました（次の起動からこの値で始まります）")
except Exception as _e:
    print(f"⚠️ UI初期値の更新をスキップ（ui-config.jsonが未生成かも）: {_e}")

# ===== 保存先は必ずドライブ（2026-12-10：生徒さんから「画像が保存できない」） =====
#   設定画面で保存先を Colab の中（/content/… でドライブの外）にしていると、切断で消える。
#   「作った画像を毎回保存する」がオフだと、作っても保存されない。この2つだけ直す（ほかの設定は触らない）
_cfg_path = os.path.join(WEBUI_DIR, 'config.json')
try:
    with open(_cfg_path, encoding='utf-8') as _f:
        _c = json.load(_f)
    _fixed = []
    for _k, _v in list(_c.items()):
        if not (_k.startswith('outdir') and isinstance(_v, str) and _v.strip()):
            continue
        _abs = _v if os.path.isabs(_v) else os.path.join(WEBUI_DIR, _v)
        if not os.path.realpath(_abs).startswith('/content/drive/'):
            _c[_k] = ''   # 空欄＝WebUIの既定の場所（ドライブの stable-diffusion-webui/outputs）
            _fixed.append(f'{_k}（元：{_v}）')
    if _c.get('samples_save') is False:
        _c['samples_save'] = True
        _fixed.append('作った画像を毎回保存する（オフ→オン）')
    if _fixed:
        with open(_cfg_path, 'w', encoding='utf-8') as _f:
            json.dump(_c, _f, ensure_ascii=False, indent=4)
        print('✅ 保存先をドライブに直しました：' + '、'.join(_fixed))
except FileNotFoundError:
    pass   # 初回はまだ無い＝既定のドライブの場所に保存される
except Exception as _e:
    print(f'⚠️ 保存先の確認をスキップ：{_e}')

_start_resource_watch()
print("起動中...（1〜2分ほどで、下に https://〜.gradio.live のリンクが出ます）")
print("★もし生成の途中で切れたら、いちばん下の [監視] の行をそのまま送ってください。")
print("※このセルは動かしたままにしてください。止めるとリンクも切れます。\n")

# ★「-u」と PYTHONUNBUFFERED の両方が必要。
#   どちらか欠けると出力が溜め込まれ、gradioのアドレスが画面に出てこない
#   （2026-08-19b：アドレスが表示されないという報告を受けて修正）
_T_LAUNCH = time.time()
_launch_cmd = (f'{VENV_PYTHON} -u launch.py --share --enable-insecure-extension-access '
               f'--disable-safe-unpickle --no-half-vae --skip-install')


def _start_webui():
    return subprocess.Popen(_launch_cmd, shell=True, cwd=WEBUI_DIR, text=True, bufsize=1,
                            env=dict(os.environ, PYTHONUNBUFFERED='1', MPLBACKEND='Agg'),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


# ★出力を垂れ流さない（2026-08-24d）
#   生成のたびに出る進捗バー（12%|█▌ …）を全部ノートブックに書き込むと、
#   保存されるファイルが巨大になり、次に開いたとき真っ黒のまま開けなくなる。
#   ブラウザのメモリも食い潰すため、生成中に切れる原因にもなりうる。
_PROGRESS_RE = re.compile(r'\d+%\|')
_IMPORTANT_RE = re.compile(r'(Error|error|ERROR|Traceback|Exception|Errno|gradio\.live|\[監視\])')
_MAX_LINES = 3000
_shown = False
_backup_url = None
_marks = {}                 # 区切りの時刻：weights=モデル読込開始 / local=本体起動 / model=モデル読込完了
_local_seen = threading.Event()
_local_port = [7860]


def _fmt_min(sec):
    sec = max(0, int(sec))
    return f'{sec // 60}分{sec % 60:02d}秒'


def _print_timing(why):
    """★区切りごとの所要時間（2026-12-05a）。遅い時に「どこが遅いか」をすぐ分けるため。
    準備＝Python・部品を入れる所／読み込み＝拡張機能など／モデル＝絵のモデルをドライブから読む所"""
    try:
        parts = [f'準備 {_fmt_min(_T_LAUNCH - _T0)}']
        if 'weights' in _marks:
            parts.append(f'拡張機能など {_fmt_min(_marks["weights"] - _T_LAUNCH)}')
            if 'model' in _marks:
                parts.append(f'モデル {_fmt_min(_marks["model"] - _marks["weights"])}')
        parts.append(f'合計 {_fmt_min(time.time() - _T0)}')
        line = '  /  '.join(parts)
        print(f'[時間] {why}：{line}', flush=True)
        jst = time.strftime('%m/%d %H:%M', time.gmtime(time.time() + 9 * 3600))
        with open(SESSION_LOG, 'a', encoding='utf-8') as _lf:
            _lf.write(f'{jst}  [時間] {why}：{line}\n')
    except Exception:
        pass


def _show_link(url, label):
    print('\n' + '=' * 54)
    print(f'  ★ Stable Diffusion はこちらから開いてください{label}')
    print(f'  {url}')
    print('=' * 54 + '\n', flush=True)


_cur_url = [None]     # いま使えるリンク（見張りが開けるか調べる）
_gen = [0]            # 起動の回数（立ち上げ直した時、前の回の見張りを終わらせる）


def _make_cf():
    """Cloudflare の予備リンクを作って URL を返す（作れなければ None）。
    起動直後の予備リンクと、途中でリンクが切れた時の作り直しの両方で使う"""
    _bin = '/content/cloudflared'
    if not os.path.exists(_bin):
        _r = subprocess.run(
            f'curl -sfL -o {_bin} https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64'
            f' && chmod +x {_bin}', shell=True, capture_output=True, text=True)
        if _r.returncode != 0 or not os.path.exists(_bin):
            return None
    _old = globals().get('_cloudflared_proc')
    if _old is not None and _old.poll() is None:
        try:
            _old.terminate()
        except Exception:
            pass
    try:
        _cp = subprocess.Popen([_bin, 'tunnel', '--no-autoupdate', '--url', f'http://127.0.0.1:{_local_port[0]}'],
                               text=True, bufsize=1, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except Exception:
        return None
    globals()['_cloudflared_proc'] = _cp
    _found = threading.Event()
    _box = []

    def _read():
        for _l in _cp.stdout:      # 最後まで読み捨てる（止めるとトンネルが止まる）
            _m = re.search(r'https://[a-z0-9-]+\.trycloudflare\.com', _l)
            if _m and not _box:
                _box.append(_m.group(0))
                _found.set()

    threading.Thread(target=_read, daemon=True).start()
    return _box[0] if _found.wait(120) else None


def _reachable(url):
    """リンクが開けるか。つながらない・サーバー側のエラー（5xx）だけを「切れた」とみなす"""
    import urllib.request, urllib.error
    try:
        urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=20).read(1)
        return True
    except urllib.error.HTTPError as e:
        return e.code < 500
    except Exception:
        return False


def _slog(line):
    try:
        jst = time.strftime('%m/%d %H:%M', time.gmtime(time.time() + 9 * 3600))
        with open(SESSION_LOG, 'a', encoding='utf-8') as _lf:
            _lf.write(f'{jst}  {line}\n')
    except Exception:
        pass


def _link_watch(gen):
    """★2026-12-13：リンクを出した後も1分ごとに開けるか調べる。本体は動いているのに
    共有リンクだけ切れる（ブラウザ側は「止まった」ように見える）ことへの備え。
    3回続けて開けなかったら、Cloudflare の新しいリンクを作って出し直す"""
    _bad = 0
    while _gen[0] == gen:
        time.sleep(60)
        if _gen[0] != gen:
            return
        _u = _cur_url[0]
        if not _u:
            continue
        if _reachable(_u):
            _bad = 0
            continue
        _bad += 1
        if _bad < 3:
            continue
        _bad = 0
        _slog(f'[監視] 共有リンクが開けなくなりました：{_u}')
        print('\n⚠️ 共有リンクが開けなくなったので、新しいリンクを作ります（1分ほど）…', flush=True)
        _n = _make_cf()
        if _n and _gen[0] == gen:
            global _backup_url
            _backup_url = _n
            _cur_url[0] = _n
            _slog(f'[監視] 新しいリンクを作りました：{_n}')
            _show_link(_n, '（リンクが切れたので作り直しました。画面を開き直してください）')
        else:
            _slog('[監視] 新しいリンクを作れませんでした')
            print('⚠️ 新しいリンクを作れませんでした。1分後にもう一度試します', flush=True)


_BACKUP_WAIT = 180   # 本体が起動してから、gradio.live のリンクをこの秒数だけ待つ


def _backup_tunnel():
    """★予備のリンク（2026-12-05a）。
    2026-12-04：本体は起動済み（Running on local URL）なのに gradio.live のリンクだけが
    18分出ず、エラーも出ないまま止まった。gradio の共有リンク作成は待ち時間の上限が無く、
    つながらないと黙って待ち続ける。本体はその間も動いているので、別会社のサービス
    （Cloudflare）で外から開ける道を作る。gradio のリンクが後から出ても害は無い。"""
    global _backup_url
    _ev = _local_seen
    _ev.wait()
    _deadline = time.time() + _BACKUP_WAIT
    while time.time() < _deadline:
        if _shown or _local_seen is not _ev:   # 見つかった／セルが実行し直された
            return
        time.sleep(5)
    if _shown or _local_seen is not _ev:
        return
    print(f'\n⚠️ {_BACKUP_WAIT // 60}分待っても gradio.live のリンクが出ないので、予備のリンクを作ります（1分ほど）…', flush=True)
    _u = _make_cf()
    if _u is None:
        print('⚠️ 予備のリンクを作れませんでした。セルを止めて、もう一度実行してください。', flush=True)
        return
    _backup_url = _u
    _cur_url[0] = _u
    _show_link(_u, '（予備のリンク）')
    _print_timing('予備のリンクが出るまで')


_AUTO_RESTART = bool(_opt('自動で立ち上げ直す', True))
_MAX_RESTART = 3
_restarts = 0
_p = None
try:
    while True:
        # ★2026-12-13：本体が途中で落ちても、自動で立ち上げ直す（メモリ不足で止められた時・画面の「再起動」を押した時も）。
        #   起動できないまま終わった時は繰り返さない（部品の問題なので、やり直しても同じ）
        _gen[0] += 1
        _T_LAUNCH = time.time()
        _shown = False
        _backup_url = None
        _marks = {}
        _cur_url[0] = None
        _local_seen = threading.Event()
        _p = _start_webui()
        threading.Thread(target=_backup_tunnel, daemon=True).start()
        threading.Thread(target=_link_watch, args=(_gen[0],), daemon=True).start()
        _printed = 0
        _skipped = 0
        for _raw in _p.stdout:
            # 進捗バーは \r で上書きされる。最後の状態だけ見ればよい
            _line = _raw.split('\r')[-1] if '\r' in _raw else _raw
            if _PROGRESS_RE.search(_line):
                _skipped += 1
                continue
            if _printed >= _MAX_LINES and not _IMPORTANT_RE.search(_line):
                _skipped += 1
                if _skipped % 2000 == 0:
                    print(f'…（出力が多いため省略中：{_skipped}行。エラーと監視は必ず表示します）', flush=True)
                continue
            print(_line, end='' if _line.endswith('\n') else '\n')
            _printed += 1
            # ★区切りの記録（行の中身は WebUI 1.10 の表示に合わせている）
            if 'weights' not in _marks and _line.startswith('Loading weights'):
                _marks['weights'] = time.time()
            if not _local_seen.is_set() and 'Running on local URL' in _line:
                _mp = re.search(r':(\d+)\s*$', _line.strip())
                if _mp:
                    _local_port[0] = int(_mp.group(1))
                _marks['local'] = time.time()
                _local_seen.set()
            if 'model' not in _marks and _line.startswith('Model loaded in'):
                _marks['model'] = time.time()
                _print_timing('モデルの読み込みまで')
            if 'gradio.live' in _line and not _shown:
                _url = [w for w in _line.split() if 'gradio.live' in w]
                if _url:
                    _shown = True
                    _cur_url[0] = _url[0].rstrip(chr(34) + chr(39) + ",")
                    _show_link(_cur_url[0], '')
                    _print_timing('リンクが出るまで')
        _rc = _p.wait()
        _up = _local_seen.is_set()
        _gen[0] += 1   # この回の見張りを終わらせる
        _cp = globals().get('_cloudflared_proc')
        if _cp is not None and _cp.poll() is None:
            _cp.terminate()   # 本体が止まったら予備のリンクも閉じる
        _hint = 'メモリ不足で止められた可能性が高いです。' if _rc in (-9, 137) else ''
        _slog(f'[監視] 本体が止まりました（終了コード {_rc}）{_hint}')
        if _up and _AUTO_RESTART and _restarts < _MAX_RESTART:
            _restarts += 1
            print('\n' + '=' * 54)
            print(f'  ⚠️ 本体が止まりました（終了コード {_rc}）。{_hint}')
            print(f'  自動で立ち上げ直します（{_restarts}/{_MAX_RESTART}回目）。1〜2分で新しいリンクが出ます。')
            print('  出たら、そのリンクを開き直して Generate を押し直してください')
            print('=' * 54, flush=True)
            _slog(f'[監視] 自動で立ち上げ直します（{_restarts}/{_MAX_RESTART}回目）')
            time.sleep(5)
            continue
        if _up:
            print('\n' + '=' * 54)
            print(f'  【停止】本体が止まりました（終了コード {_rc}）。{_hint}')
            if _AUTO_RESTART:
                print(f'  自動の立ち上げ直しを{_MAX_RESTART}回行いましたが、また止まりました')
            print('  すぐ上の [監視] の行と、赤い文字があればその最後の数行を田口さんに送ってください')
            print('=' * 54)
        break
except BaseException:
    # セルを止めた時など：本体と予備のリンクを残さない（残すと、もう一度▶を押した時にぶつかる）
    _gen[0] += 1
    if _p is not None and _p.poll() is None:
        try:
            subprocess.run(f'pkill -P {_p.pid}', shell=True)
            _p.terminate()
        except Exception:
            pass
    _cp = globals().get('_cloudflared_proc')
    if _cp is not None and _cp.poll() is None:
        _cp.terminate()
    raise

# ★リンクが出ないまま終わった＝失敗。黙って終わらせず、何が起きたかを必ず出す
#   （2026-08-19c：エラーが出ているのに「アドレスが出ない」としか分からず、
#     原因の切り分けに何往復もしたため追加）
_cp = globals().get('_cloudflared_proc')
if _cp is not None and _cp.poll() is None:
    _cp.terminate()   # 本体が止まったら予備のリンクも閉じる
if not _shown and _backup_url is None:
    print('\n' + '=' * 54)
    print('  ⚠️ アドレスが出ないまま終了しました')
    print('=' * 54)
    print('  上に出ている赤い文字（Traceback）の【最後の1行】を')
    print('  田口さんに送ってください。それだけで原因が分かります。')
    print('  ※長い部分は全部ノイズなので、送らなくて大丈夫です。')
    print('=' * 54)
