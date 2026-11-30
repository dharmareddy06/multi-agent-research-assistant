from typing import Any

from pydantic import BaseModel

# Strict mode guarantees structure. Pydantic enforces value rules afterwards.
_DROP = {
    "title", "default", "format", "pattern", "minLength", "maxLength", "minimum", "maximum",
    "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "minItems", "maxItems", "uniqueItems",
}  # fmt: skip


def strict_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON schema in the form strict mode needs: closed objects, every field required."""
    return _convert(model.model_json_schema())


def _convert(node: Any) -> Any:
    if isinstance(node, list):
        return [_convert(item) for item in node]
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key in ("properties", "$defs"):
            # These keys are names chosen by us, not schema keywords.
            out[key] = {name: _convert(child) for name, child in value.items()}
        elif key in ("enum", "const", "required"):
            out[key] = value
        elif key not in _DROP:
            out[key] = _convert(value)
    if "const" in out:
        out["enum"] = [out.pop("const")]
    if out.get("type") == "object":
        if "properties" not in out or out.get("additionalProperties"):
            raise TypeError("Strict schemas need fixed fields. Use a list of models, not a dict.")
        out["required"] = list(out["properties"])
        out["additionalProperties"] = False
    return out
