# The car model

The race car in the dashboard is our own design, made from numbers. It is not a copy of a real car.
You only need this folder if you want to change it. It needs Python 3.11 and Blender as a Python package:

```powershell
py -3.11 -m venv .venv-model
```

```powershell
.venv-model\Scripts\python -m pip install bpy==4.5.18 pillow
```

Then run these three, in this order:

| Script | What it does |
|---|---|
| `car.py` | builds the shape and saves `car.blend`, which you can open in Blender |
| `paint.py` | draws windows, lamps, gaps and number fields: `paint.webp`, `rough.webp`, `glow.webp` |
| `export.py` | bakes the shade into the corners and saves `car.json` |

The results go to `project_hybrid/web/model/`. The colour and the number are painted in the browser, see `web/car3d.js`.
