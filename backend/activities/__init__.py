import os
import importlib
import pkgutil
import sys

# Support stdout encoding on Windows
if sys.stdout.encoding != 'utf-8':
    try:
        # pyrefly: ignore [missing-attribute]
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
if sys.stderr.encoding != 'utf-8':
    try:
        # pyrefly: ignore [missing-attribute]
        sys.stderr.reconfigure(encoding='utf-8')
    except Exception:
        pass

ACTIVITY_REGISTRY = {}
ALL_ACTIVITIES = []

def register_activity(module):
    ALL_ACTIVITIES.append(module)
    if hasattr(module, 'trigger_keywords'):
        for kw in module.trigger_keywords:
            if kw not in ACTIVITY_REGISTRY:
                ACTIVITY_REGISTRY[kw] = []
            ACTIVITY_REGISTRY[kw].append(module)

def load_activities():
    global ACTIVITY_REGISTRY, ALL_ACTIVITIES
    ACTIVITY_REGISTRY.clear()
    ALL_ACTIVITIES.clear()
    
    package_dir = os.path.dirname(__file__)
    for _, module_name, _ in pkgutil.iter_modules([package_dir]):
        if module_name == '__init__':
            continue
        try:
            module = importlib.import_module(f"activities.{module_name}")
            register_activity(module)
            print(f"[Activity] Loaded plugin: {module_name}")
        except Exception as e:
            try:
                module = importlib.import_module(f"backend.activities.{module_name}")
                register_activity(module)
                print(f"[Activity] Loaded plugin (via backend prefix): {module_name}")
            except Exception as e2:
                print(f"[Activity] Failed to load plugin {module_name}: {e} | {e2}")

# Initial load
load_activities()
