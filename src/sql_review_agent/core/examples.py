import json
from importlib.resources import files

from ..errors import AppError
from .models import FileInput, SQLRequest

EXAMPLE_PATHS = {
    "null": "example.sql",
    "join": "reports/customer_totals.sql",
    "valid": "valid_ratio.sql",
}


def example(name: str, dialect="postgres") -> SQLRequest:
    if name not in EXAMPLE_PATHS:
        raise AppError(
            "example_not_found", "Choose a supplied example: null, join or valid.", status_code=404
        )
    data = files("sql_review_agent").joinpath("data")
    request = {
        "dialect": dialect,
        "files": [
            FileInput(path=EXAMPLE_PATHS[name], content=data.joinpath(name + ".sql").read_text())
        ],
        "metadata": json.loads(data.joinpath("schema.json").read_text())
        if name == "join"
        else None,
    }
    return SQLRequest.model_validate(request)
