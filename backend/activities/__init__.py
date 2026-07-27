import os, importlib, pkgutil, sys

# Support stdout encoding on Windows
for s in (sys.stdout, sys.stderr):
    if getattr(s, 'encoding', None) != 'utf-8':
        try:
            # pyrefly: ignore [missing-attribute]
            s.reconfigure(encoding='utf-8')
        except Exception:
            pass

# Ensure parent directories (backend and project) are in sys.path
activities_dir = os.path.dirname(os.path.abspath(__file__))
backend_dir = os.path.dirname(activities_dir)
project_dir = os.path.dirname(backend_dir)

for d in (backend_dir, project_dir):
    if d not in sys.path:
        sys.path.insert(0, d)

ACTIVITY_REGISTRY = {}
ALL_ACTIVITIES = []

def register_activity(module):
    ALL_ACTIVITIES.append(module)
    for kw in getattr(module, 'trigger_keywords', []):
        ACTIVITY_REGISTRY.setdefault(kw, []).append(module)

def load_activities():
    ACTIVITY_REGISTRY.clear()
    ALL_ACTIVITIES.clear()
    pkg_name = __package__ if __package__ else "activities"
    for _, name, _ in pkgutil.iter_modules([activities_dir]):
        if name == '__init__':
            continue
        try:
            mod = importlib.import_module(f".{name}", package=pkg_name)
            register_activity(mod)
            print(f"[Activity] Loaded plugin: {name}")
        except Exception as e:
            try:
                mod = importlib.import_module(f"activities.{name}")
                register_activity(mod)
                print(f"[Activity] Loaded plugin (via fallback activities): {name}")
            except Exception as e2:
                try:
                    mod = importlib.import_module(f"backend.activities.{name}")
                    register_activity(mod)
                    print(f"[Activity] Loaded plugin (via fallback backend.activities): {name}")
                except Exception as e3:
                    print(f"[Activity] Failed to load plugin {name}: {e} | {e2} | {e3}")

load_activities()

