import os, importlib, pkgutil, sys

# Support stdout encoding on Windows
for s in (sys.stdout, sys.stderr):
    if getattr(s, 'encoding', None) != 'utf-8':
        try:
            # pyrefly: ignore [missing-attribute]
            s.reconfigure(encoding='utf-8')
        except Exception:
            pass

ACTIVITY_REGISTRY = {}
ALL_ACTIVITIES = []

def register_activity(module):
    ALL_ACTIVITIES.append(module)
    for kw in getattr(module, 'trigger_keywords', []):
        ACTIVITY_REGISTRY.setdefault(kw, []).append(module)

def load_activities():
    ACTIVITY_REGISTRY.clear()
    ALL_ACTIVITIES.clear()
    for _, name, _ in pkgutil.iter_modules([os.path.dirname(__file__)]):
        if name == '__init__':
            continue
        try:
            register_activity(importlib.import_module(f"activities.{name}"))
            print(f"[Activity] Loaded plugin: {name}")
        except Exception as e:
            try:
                register_activity(importlib.import_module(f"backend.activities.{name}"))
                print(f"[Activity] Loaded plugin (via backend prefix): {name}")
            except Exception as e2:
                print(f"[Activity] Failed to load plugin {name}: {e} | {e2}")

load_activities()
