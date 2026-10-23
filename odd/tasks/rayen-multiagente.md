# rayen-multiagente

Objetivo: pasar el agente único de la EP2 a una orquestación **multi-agente jerárquica**
(Manager + 3 trabajadores), según lo visto en clases (Serial vs Jerárquico), cambiando lo mínimo:
mismo framework (LangChain/LangGraph), mismas 12 herramientas, mismo reglamento y mismas barreras.

Rama: `feature/rayen-ep2-multiagente` (desde `feature/rayen-ep2-revision-final`).

## Decisiones
- Jerárquico (no serial): el flujo cambia según el caso (préstamo/renovación/devolución/espera) y el
  Manager debe poder re-delegar si un resultado no basta.
- Se mantiene LangChain + LangGraph (no se migra a CrewAI): el patrón es el mismo, el costo de cambio es menor.
- El modo agente único queda disponible (`RAYEN_MODO_AGENTE=unico`) como línea base comparable.
- La autorización de escrituras sigue ligada al mensaje REAL del socio, no al texto que redacta el Manager.

## Tareas
- [x] T1 `rayen/multiagente.py`: 3 trabajadores + Manager con herramientas de delegación
- [x] T2 `rayen/agente.py`: modo, estado `mensaje_usuario`, eventos de subgrafos (delegación / informe)
- [x] T3 `app.py` y `scripts/ejecutar_escenarios.py`: mostrar delegaciones
- [x] T4 Pruebas: flujo jerárquico, autorización, re-trabajo, modo único intacto
- [ ] T5 README + presentación actualizados

## Verificación
- Línea base: 42 pruebas pasan (`python -m pytest`).
- Test-first: pruebas nuevas en `tests/test_multiagente.py` (RED antes de implementar).
