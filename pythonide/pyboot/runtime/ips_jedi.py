import json
import traceback


def setup():
    try:
        import jedi_worker

        return bool(jedi_worker.init_jedi())
    except Exception:
        traceback.print_exc()
        return False


def _safe_call(method_name, source, line, col, *context):
    try:
        import jedi_worker

        return getattr(jedi_worker, method_name)(source, line, col, *context)
    except Exception:
        return json.dumps({"items": []}, ensure_ascii=False)


def do_complete(source, line, col):
    return _safe_call("do_complete", source, line, col)


def do_signature(source, line, col):
    return _safe_call("do_sig", source, line, col)


def do_goto(source, line, col, path=None, project_root=None):
    return _safe_call("do_goto", source, line, col, path, project_root)


def do_hover(source, line, col):
    return _safe_call("do_hover", source, line, col)
