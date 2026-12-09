from pathlib import Path
import json
import shutil
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from catalog import MAIN, EXTRAS

root=Path(__file__).resolve().parents[1]
out=root/"dist"
out.mkdir(exist_ok=True)
shutil.copytree(root/"static",out/"static",dirs_exist_ok=True)
page=(root/"templates/index.html").read_text(encoding="utf-8")
page=page.replace("{{ csrf }}","demo").replace('"/static/','"./static/')
page=page.replace('<script defer src="./static/app.js"></script>','<script defer src="./static/demo-catalog.js"></script><script defer src="./static/pages-demo.js"></script><script defer src="./static/app.js"></script>')
page=page.replace('<main>','<main><aside class="demo-banner">ДЕМО · Только тестовые записи на этом устройстве. Не вводите реальные данные.</aside>')
page=page.replace('Пароль<input type="password"','Демо-пароль: demo<input type="password"')
(out/"index.html").write_text(page,encoding="utf-8")
(out/"static/demo-catalog.js").write_text("window.BARBER_CATALOG="+json.dumps({"main":MAIN,"extras":EXTRAS},ensure_ascii=False)+";",encoding="utf-8")
(out/".nojekyll").touch()
