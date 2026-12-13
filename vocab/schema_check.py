"""A small strict checker for the JSON Schema subset vocab/grok_schema.json uses.

The Mouth validates every Grok answer with this, because xAI supports only
"a practical subset" of JSON Schema (docs/VOCAB.md section 8). Standard library only.
Supported: type (object, array, string, integer), enum, required,
additionalProperties false, properties, items, maxItems, maxLength.
"""

TYPES = {"object": dict, "array": list, "string": str, "integer": int}


def errors(value, schema: dict, path: str = "$") -> list[str]:
    out: list[str] = []
    t = schema.get("type")
    if t is not None:
        py = TYPES[t]
        if not isinstance(value, py) or (t == "integer" and isinstance(value, bool)):
            return [f"{path}: expected {t}"]
    if t == "string" and "maxLength" in schema and len(value) > schema["maxLength"]:
        out.append(f"{path}: longer than {schema['maxLength']} characters")
    if "enum" in schema and value not in schema["enum"]:
        out.append(f"{path}: not in enum")
    if t == "object":
        props = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                out.append(f"{path}: missing {key}")
        if schema.get("additionalProperties") is False:
            out += [f"{path}: unexpected key {k!r}" for k in value if k not in props]
        for key, sub in props.items():
            if key in value:
                out += errors(value[key], sub, f"{path}.{key}")
    if t == "array":
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            out.append(f"{path}: more than {schema['maxItems']} items")
        for i, item in enumerate(value):
            out += errors(item, schema.get("items", {}), f"{path}[{i}]")
    return out
