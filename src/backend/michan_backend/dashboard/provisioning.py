"""Whole-manifest validation and order-independent catalog identity."""

from typing import Any

from .canonical import identifier, number

KINDS = {
    "DHT11": {"temperature", "humidity"},
    "LDR": {"light"},
    "REED": {"door_open"}
}
UNITS = {
    "temperature": "Cel",
    "humidity": "%",
    "light": "raw",
    "door_open": "state"
}


def fields(value: object, names: str) -> None:
    """Require exactly the named fields in a plain manifest object."""
    if type(value) is not dict or set(value) != set(names.split()):
        raise ValueError("Invalid fields")


def name(value: object) -> str:
    """Validate a bounded UTF-8 display name without trimming or rewriting it."""
    if not isinstance(value, str) or not 1 <= len(value) <= 128 or "\x00" in value:
        raise ValueError("Invalid name")

    value.encode("utf-8")

    return value


def validate(value: object, gateway_id: str) -> dict[str, Any]:
    """Validate and canonicalize the complete one-Gateway provisioning manifest."""
    fields(value, "schema_version gateway devices sensors")
    if number(value["schema_version"]) != 1:
        raise ValueError("Invalid manifest version")

    fields(value["gateway"], "gateway_id name")
    gateway = value["gateway"]
    if identifier(gateway["gateway_id"], 64) != gateway_id:
        raise ValueError("Gateway configuration mismatch")

    result = {
        "schema_version": 1,
        "gateway": {"gateway_id": gateway_id, "name": name(gateway["name"])},
        "devices": [],
        "sensors": [],
    }
    for group, key, kinds in (
        ("devices", "device_id", {"FAN", "SERVO", "LED"}),
        ("sensors", "sensor_id", set(KINDS)),
    ):
        if type(value[group]) is not list:
            raise ValueError("Array required")

        seen = set()
        for item in value[group]:
            fields(
                item,
                f"{key} gateway_id name type"
                + (" quantities" if group == "sensors" else ""),
            )
            item_id = identifier(item[key])
            if (
                item_id in seen
                or item["gateway_id"] != gateway_id
                or item["type"] not in kinds
            ):
                raise ValueError("Invalid registry")

            seen.add(item_id)
            entry = {
                key: item_id,
                "gateway_id": gateway_id,
                "name": name(item["name"]),
                "type": item["type"],
            }
            if group == "sensors":
                if type(item["quantities"]) is not list:
                    raise ValueError("Array required")

                quantities = []
                for domain in item["quantities"]:
                    fields(domain, "quantity unit numeric_kind minimum maximum")
                    quantity = domain["quantity"]
                    if (
                        quantity not in KINDS[item["type"]]
                        or domain["unit"] != UNITS[quantity]
                    ):
                        raise ValueError("Invalid quantity or unit")

                    kind = "number" if item["type"] == "DHT11" else "integer"
                    minimum, maximum = (
                        number(domain["minimum"]),
                        number(domain["maximum"]),
                    )
                    if domain["numeric_kind"] != kind or minimum > maximum:
                        raise ValueError("Invalid domain")

                    if quantity in {"light", "door_open"} and (minimum, maximum) != (
                        0,
                        1023 if quantity == "light" else 1,
                    ):
                        raise ValueError("Invalid fixed domain")

                    quantities.append(
                        {
                            "quantity": quantity,
                            "unit": domain["unit"],
                            "numeric_kind": kind,
                            "minimum": minimum,
                            "maximum": maximum,
                        }
                    )

                if {domain["quantity"] for domain in quantities} != KINDS[
                    item["type"]
                ] or len(quantities) != len(KINDS[item["type"]]):
                    raise ValueError("Invalid quantity set")

                entry["quantities"] = sorted(
                    quantities, key=lambda domain: domain["quantity"]
                )

            result[group].append(entry)

        result[group].sort(key=lambda entry: entry[key])

    return result
