# ============================================================
# Forge Neo 試験起動の入口（2026-12-09 から forge_neo.py に一本化）
#   試験で直したことは全部 forge_neo.py に入っている。ここは最新の forge_neo.py を取ってきて動かすだけ
#   （試験用に配ったセルをそのまま使えるように残している）
# ★IPythonのマジック（!・%）は書かない
# ============================================================
import os as _os
_FN_URL = 'https://api.github.com/repos/akiterupapa-cpu/sd-colab-setup/contents/forge_neo.py?ref=main'
if _os.system(f'curl -sfL -H "Accept: application/vnd.github.raw" "{_FN_URL}" -o /content/forge_neo.py') != 0:
    raise SystemExit('【中断】起動用のファイルを取得できませんでした。もう一度▶を押してください')
exec(open('/content/forge_neo.py', encoding='utf-8').read())
