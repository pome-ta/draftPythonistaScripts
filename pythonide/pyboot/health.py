"""Retired health-data compatibility API; no native access.

Existing imports and signatures are retained for saved user projects.
Availability is false and every authorization/read/write call fails
explicitly. Statistics over caller-provided records remain pure Python.
"""

class HealthError(RuntimeError):
    def __init__(self, message="Health data access is no longer available in PythonIDE.", code="feature_removed", domain="native_module.health"):
        super().__init__(message)
        self.code = code
        self.domain = domain

def _unavailable():
    raise HealthError()

def is_available():
    return False

def authorization_status(type_id):
    return "unavailable"

def sharing_authorization_status(type_id):
    return "unavailable"

def authorization_details(type_id):
    return {"type_id": str(type_id), "sharing": "unavailable", "read": "unavailable",
            "read_status_private": True, "available": False, "reason": "feature_removed"}

def request_authorization(read=None, write=None):
    _unavailable()

def query_steps(start=None, end=None):
    _unavailable()

def query_heart_rate(start=None, end=None):
    _unavailable()

def query_weight(limit=10):
    _unavailable()

def save_weight(kg, timestamp=None):
    _unavailable()

def query_workouts(limit=20):
    _unavailable()

def query_sleep(start=None, end=None):
    _unavailable()

def query_quantity(type_id, start=None, end=None, unit='count'):
    _unavailable()

def query_blood_pressure(start=None, end=None):
    _unavailable()

def summarize_blood_pressure(records=None, start=None, end=None):
    """Return simple non-diagnostic blood pressure statistics.

    The result includes count, latest, average, minimum, and maximum values for
    systolic and diastolic pressure. It does not classify or diagnose readings.
    """
    rows = list(records if records is not None else query_blood_pressure(start=start, end=end))
    if not rows:
        return {"count": 0, "latest": None}

    systolic_values = [float(row["systolic"]) for row in rows if "systolic" in row]
    diastolic_values = [float(row["diastolic"]) for row in rows if "diastolic" in row]
    if not systolic_values or not diastolic_values:
        return {"count": 0, "latest": None}

    sorted_rows = sorted(rows, key=lambda row: float(row.get("start", 0)), reverse=True)

    def stats(values):
        return {
            "avg": sum(values) / len(values),
            "min": min(values),
            "max": max(values),
        }

    return {
        "count": min(len(systolic_values), len(diastolic_values)),
        "latest": sorted_rows[0],
        "systolic": stats(systolic_values),
        "diastolic": stats(diastolic_values),
        "unit": "mmHg",
    }

def _removed_async(operation, budget):
    from native_module_runtime import constrained_budget, submit
    return submit("health", operation, lambda report: _unavailable(),
                  budget=constrained_budget(budget, max_bytes=4096, timeout_seconds=1, max_concurrent=4))

def request_authorization_async(read=None, write=None, *, budget=None):
    return _removed_async('request_authorization', budget)

def query_steps_async(start=None, end=None, *, budget=None):
    return _removed_async('query_steps', budget)

def query_heart_rate_async(start=None, end=None, *, budget=None):
    return _removed_async('query_heart_rate', budget)

def query_weight_async(limit=10, *, budget=None):
    return _removed_async('query_weight', budget)

def save_weight_async(kg, timestamp=None, *, budget=None):
    return _removed_async('save_weight', budget)

def query_workouts_async(limit=20, *, budget=None):
    return _removed_async('query_workouts', budget)

def query_sleep_async(start=None, end=None, *, budget=None):
    return _removed_async('query_sleep', budget)

def query_quantity_async(type_id, start=None, end=None, unit='count', *, budget=None):
    return _removed_async('query_quantity', budget)

def query_blood_pressure_async(start=None, end=None, *, budget=None):
    return _removed_async('query_blood_pressure', budget)

__all__ = ['is_available', 'request_authorization', 'authorization_status', 'sharing_authorization_status', 'authorization_details', 'query_steps', 'query_heart_rate', 'query_weight', 'save_weight', 'query_workouts', 'query_sleep', 'query_quantity', 'query_blood_pressure', 'summarize_blood_pressure', 'request_authorization_async', 'query_steps_async', 'query_heart_rate_async', 'query_weight_async', 'save_weight_async', 'query_workouts_async', 'query_sleep_async', 'query_quantity_async', 'query_blood_pressure_async', 'HealthError']
