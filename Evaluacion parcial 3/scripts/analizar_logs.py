"""Analiza rayen.log, spans.jsonl y audit.jsonl y escribe docs/evidencias/analisis_logs.md."""
import sys
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from rayen import analisis_logs  # noqa: E402

r = analisis_logs.analizar()
md = analisis_logs.a_markdown(r)
destino = RAIZ / "docs" / "evidencias" / f"analisis_logs_{datetime.now():%Y%m%d_%H%M}.md"
destino.parent.mkdir(parents=True, exist_ok=True)
destino.write_text(md, encoding="utf-8")
print(md)
print(f"Guardado en {destino.relative_to(RAIZ)}")
