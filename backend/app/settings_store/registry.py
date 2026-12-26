# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Definition of every runtime setting: kind, default and the env field that locks it."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from app.render_limits import DEFAULT_MAX_CONCURRENT_RENDERS
from app.services.errors import DEFAULT_LOOKUP_BATCH_DEADLINE_S
from app.sheets.limits import DEFAULT_MAX_ACTIVE, DEFAULT_MAX_ACTIVE_PER_TYPE

Kind = Literal["str", "int", "float", "bool", "url", "secret", "enum"]


@dataclass(frozen=True)
class SettingDef:
    key: str
    kind: Kind
    default: Any
    env_field: str | None
    choices: tuple[str, ...] = ()
    deprecated: bool = False
    """Registered and still loaded, but hidden from ``describe`` (replaced by something newer)."""


def _integration(
    name: str,
    *,
    secrets: tuple[tuple[str, str], ...] = (),
    timeout: float = 5.0,
    web: bool = False,
) -> list[SettingDef]:
    defs = [SettingDef(f"integrations.{name}.url", "url", "", f"{name}_url")]
    if web:
        # #247, ADR 0033: the address people open and scan; lookup links and printed codes use
        # it. Only the integrations whose items are looked up and printed have one.
        defs.append(SettingDef(f"integrations.{name}.web_url", "url", "", f"{name}_web_url"))
    for secret, secret_env in secrets:
        defs.append(SettingDef(f"integrations.{name}.{secret}", "secret", "", secret_env))
    defs.append(SettingDef(f"integrations.{name}.timeout", "float", timeout, f"{name}_timeout"))
    return defs


GROCY_LABEL_TYPES: tuple[str, ...] = ("product", "stock_entry", "chore", "battery", "recipe")
GROCY_LABEL_CONTENT_TYPES: tuple[str, ...] = (
    "qr_only",
    "qr_one_line",
    "qr_two_lines",
    "qr_three_lines",
)


GROCY_LABEL_DEFAULT_PRINTER_KEY = "integrations.grocy.label.printer"
GROCY_LABEL_DEFAULT_SHEET_TYPE_KEY = "integrations.grocy.label.sheet_type"


def grocy_label_content_type_key(label_type: str) -> str:
    return f"integrations.grocy.label.{label_type}.content_type"


def grocy_label_printer_key(label_type: str) -> str:
    return f"integrations.grocy.label.{label_type}.printer"


def grocy_label_sheet_type_key(label_type: str) -> str:
    return f"integrations.grocy.label.{label_type}.sheet_type"


def _grocy_label() -> list[SettingDef]:
    """#281 R-281-7: the Grocy label printer webhook, one content type and printer per type.

    Printers are printer slugs. A type's ``""`` uses the default target
    (``integrations.grocy.label.printer``), whose ``""`` is the first enabled tape printer
    (maintainer ruling on #281, 2026-11-14). A target on a page printer also names a sheet
    type key (R-281-13); it is read only for a page printer and checked at request time.

    P3 (spec 14.2): every key but ``enabled`` is deprecated. The mapping is the Grocy default
    plus rules (``print_rules``); the migration copied it, the keys stay stored for a downgrade
    and are hidden from ``describe``.
    """
    defs = [
        SettingDef("integrations.grocy.label.enabled", "bool", False, None),
        SettingDef(GROCY_LABEL_DEFAULT_PRINTER_KEY, "str", "", None, deprecated=True),
        SettingDef(GROCY_LABEL_DEFAULT_SHEET_TYPE_KEY, "str", "", None, deprecated=True),
    ]
    for label_type in GROCY_LABEL_TYPES:
        default = "qr_three_lines" if label_type == "stock_entry" else "qr_two_lines"
        defs.append(
            SettingDef(
                grocy_label_content_type_key(label_type),
                "enum",
                default,
                None,
                choices=GROCY_LABEL_CONTENT_TYPES,
                deprecated=True,
            )
        )
        defs.append(
            SettingDef(grocy_label_printer_key(label_type), "str", "", None, deprecated=True)
        )
        defs.append(
            SettingDef(grocy_label_sheet_type_key(label_type), "str", "", None, deprecated=True)
        )
    return defs


KEPT_LABEL_KINDS: tuple[str, ...] = ("container", "place", "thing")
KEPT_LABEL_COPIES_RANGE: tuple[int, int] = (1, 10)
"""The copies of one Kept print: the print options' own bounds (``PrintOptions.copies``)."""
KEPT_LABEL_MEDIUM = "QL 62 mm continuous"
"""The roll the Kept label formats were agreed and tested on (#173)."""
KEPT_LABEL_CONTENT_TYPES: tuple[str, ...] = (
    "qr_only",
    "qr_one_line",
    "qr_two_lines",
    "qr_three_lines",
)
"""The content types a Kept label may use: its own list, so a change to the Grocy one (a
different set of types) never changes Kept's choices."""
KEPT_LABEL_PRESETS: tuple[str, ...] = ("compact", "small_qr", "standard")
KEPT_LABEL_ORIENTATIONS: tuple[str, ...] = ("auto", "across", "along")
"""The direction of a Kept label: ``auto`` lets the medium decide (spec 5.5)."""
KEPT_LABEL_STYLES: tuple[str, ...] = (
    "kept",
    "name_first",
    "headline",
    "kind_bar",
    "tower",
    "classic",
)
"""The styles a Kept label may use, in the order the settings offer them; the same words as
``app.schemas.kept_style.KeptStyle`` (a test pins the two together: the registry cannot import
a schema that imports it back)."""


def kept_label_key(kind: str, field: str) -> str:
    return f"integrations.kept.label.{kind}.{field}"


def _kept_label() -> list[SettingDef]:
    """1.9.0 P5b (#551): the default print format of each kind of Kept item.

    One rule on the server, no copy in the client: the lookup answers it as
    ``extra["label_defaults"]``. A kind has a style and a direction; the content type and preset
    of the rc.2 label live on as the two ``classic_*`` keys, which only the Classic style reads
    (spec M11). A container prints two copies (one for each side of the box), a place and a
    thing one.
    """
    defs: list[SettingDef] = []
    for kind in KEPT_LABEL_KINDS:
        defs += [
            SettingDef(
                kept_label_key(kind, "style"), "enum", "kept", None, choices=KEPT_LABEL_STYLES
            ),
            SettingDef(
                kept_label_key(kind, "orientation"),
                "enum",
                "auto",
                None,
                choices=KEPT_LABEL_ORIENTATIONS,
            ),
            SettingDef(
                kept_label_key(kind, "classic_content_type"),
                "enum",
                "qr_three_lines",
                None,
                choices=KEPT_LABEL_CONTENT_TYPES,
            ),
            SettingDef(
                kept_label_key(kind, "classic_layout_preset"),
                "enum",
                "compact",
                None,
                choices=KEPT_LABEL_PRESETS,
            ),
            SettingDef(
                kept_label_key(kind, "copies"), "int", 2 if kind == "container" else 1, None
            ),
        ]
    return defs


PAPERLESS_ASN_PREFIX_KEY = "integrations.paperless.asn_prefix"
PAPERLESS_ASN_STALE_DAYS_KEY = "integrations.paperless.asn_stale_days"
PAPERLESS_NAME_KEY = "integrations.paperless.name"
PAPERLESS_NAME_MAX = 64
"""The most characters of a connection's name: the table's ``name`` and this setting alike."""
PAPERLESS_ASN_PREFIX_MAX = 32
PAPERLESS_ASN_STALE_DAYS_RANGE: tuple[int, int] = (1, 3650)


def _paperless_asn() -> list[SettingDef]:
    """1.9.0 P4 (#151, spec 10.4 and 10.7): the ASN label settings of the connection ``default``.

    Further connections carry their own ``name``, ``prefix`` and ``stale_days`` in their table
    row; the ``name`` of ``default`` is a setting too (its identifier stays ``default``). There
    is no padding setting: the padding belongs to a series. No environment variable locks them.
    """
    return [
        SettingDef(PAPERLESS_NAME_KEY, "str", "Paperless", None),
        SettingDef(PAPERLESS_ASN_PREFIX_KEY, "str", "ASN", None),
        SettingDef(PAPERLESS_ASN_STALE_DAYS_KEY, "int", 30, None),
    ]


KEPT_WEBHOOK_ENABLED_KEY = "webhooks.kept_label.enabled"
KEPT_WEBHOOK_SECRET_KEY = "webhooks.kept_label.secret"
KEPT_WEBHOOK_PREVIOUS_KEY = "webhooks.kept_label.secret_previous"
KEPT_WEBHOOK_PREVIOUS_UNTIL_KEY = "webhooks.kept_label.secret_previous_until"
MANAGED_KEYS: frozenset[str] = frozenset(
    {
        KEPT_WEBHOOK_ENABLED_KEY,
        KEPT_WEBHOOK_SECRET_KEY,
        KEPT_WEBHOOK_PREVIOUS_KEY,
        KEPT_WEBHOOK_PREVIOUS_UNTIL_KEY,
    }
)
"""Settings only a service writes (``SettingsStore.set_managed``): the generic write path, the
description and the export skip them. The Kept label webhook's secret lives outside the
``integrations.kept.`` prefix on purpose: a secret under it is bound to the Kept URL, and a
changed URL would silence the webhook."""


def _kept_webhook() -> list[SettingDef]:
    return [
        SettingDef(KEPT_WEBHOOK_ENABLED_KEY, "bool", False, None),
        SettingDef(KEPT_WEBHOOK_SECRET_KEY, "secret", "", None),
        SettingDef(KEPT_WEBHOOK_PREVIOUS_KEY, "secret", "", None),
        SettingDef(KEPT_WEBHOOK_PREVIOUS_UNTIL_KEY, "int", 0, None),
    ]


SPOOLMAN_LABEL_KEY_SETTINGS: tuple[tuple[str, str], ...] = (
    ("integrations.spoolman.label.nozzle_field", "nozzle_temperature"),
    ("integrations.spoolman.label.pressure_advance_field", "flowdynamics"),
    ("integrations.spoolman.label.flow_ratio_field", "flowrate"),
    ("integrations.spoolman.label.drying_temp_field", "drying_condiftions_temp"),
    ("integrations.spoolman.label.drying_time_field", "drying_condiftions_time"),
)
"""#346 R-346-5: Spoolman extra-field keys the swatch label reads (Spoolman's own spelling)."""

SPOOLMAN_LABEL_TITLE_SOURCE_KEY = "integrations.spoolman.label.title_source"


def _spoolman_label() -> list[SettingDef]:
    defs = [SettingDef(key, "str", default, None) for key, default in SPOOLMAN_LABEL_KEY_SETTINGS]
    defs.append(
        SettingDef(
            SPOOLMAN_LABEL_TITLE_SOURCE_KEY,
            "enum",
            "material",
            "spoolman_label_title_source",
            choices=("material", "name"),
        )
    )
    return defs


SPOOLMAN_AUTH_MODES: tuple[str, ...] = ("none", "basic", "header")
SPOOLMAN_AUTH_MODE_KEY = "integrations.spoolman.auth_mode"
SPOOLMAN_PASSWORD_KEY = "integrations.spoolman.password"
SPOOLMAN_HEADER_VALUE_KEY = "integrations.spoolman.header_value"

# RFC 9110 `tchar`: what a header field name may consist of.
_TCHAR = frozenset("!#$%&'*+-.^_`|~0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")
# Framing and negotiation headers the HTTP client owns; a custom auth header must not replace them.
FORBIDDEN_HEADER_NAMES = frozenset(
    {
        "host",
        "content-length",
        "transfer-encoding",
        "connection",
        "cookie",
        "accept",
        "accept-encoding",
        "proxy-authorization",
        "te",
        "upgrade",
        "expect",
        "keep-alive",
    }
)


def header_name_problem(name: str) -> str | None:
    """Why ``name`` cannot be a custom auth header name, or None when it can.

    One rule for the settings store and for the request builder: a value that reached the
    environment without passing the store is held to the same standard.
    """
    if not name or len(name) > 64 or any(c not in _TCHAR for c in name):
        return (
            "must be a header name of at most 64 characters: letters, digits and "
            "! # $ % & ' * + - . ^ _ ` | ~ (RFC 9110 token)"
        )
    if name.lower() in FORBIDDEN_HEADER_NAMES:
        return "this header is managed by the HTTP client"
    return None


def credential_problem(value: str) -> str | None:
    """Why ``value`` cannot go into a header or a Basic login, or None when it can.

    No leading or trailing whitespace (the HTTP client refuses it, and the refusal would
    quote the value) and printable ASCII only. The message never contains the value.
    """
    if value != value.strip():
        return "must not start or end with whitespace"
    if any(not 0x20 <= ord(c) <= 0x7E for c in value):
        return "must be printable ASCII"
    return None


def _spoolman_auth() -> list[SettingDef]:
    """1.9.0 P2: how Labelyard authenticates against a Spoolman behind a proxy.

    The two secrets are declared by ``_integration``; this adds the non-secret parts.
    """
    return [
        SettingDef(
            SPOOLMAN_AUTH_MODE_KEY, "enum", "none", "spoolman_auth_mode", SPOOLMAN_AUTH_MODES
        ),
        SettingDef("integrations.spoolman.username", "str", "", "spoolman_username"),
        SettingDef("integrations.spoolman.header_name", "str", "", "spoolman_header_name"),
    ]


INBOX_FRESHNESS_CHOICES: tuple[str, ...] = ("snapshot", "fresh", "fresh_with_fallback")
INBOX_INT_RANGES: dict[str, tuple[int, int]] = {
    "inbox.max_items": (1, 500),
    "inbox.expiry_days": (1, 365),
    "inbox.expiry_warning_days": (1, 30),
    "inbox.idempotency_days": (1, 90),
    "inbox.max_image_mib": (1, 1024),
}
IMAGE_INT_RANGES: dict[str, tuple[int, int]] = {
    "images.cache_budget_mib": (1, 102_400),
    "images.cache_ttl_days": (1, 365),
    "images.cache_share_percent": (10, 100),
}
INBOX_EXPIRY_KEY = "inbox.expiry_days"
INBOX_WARNING_KEY = "inbox.expiry_warning_days"


def _inbox() -> list[SettingDef]:
    defaults = {
        "inbox.max_items": 500,
        INBOX_EXPIRY_KEY: 30,
        INBOX_WARNING_KEY: 3,
        "inbox.idempotency_days": 7,
        "inbox.max_image_mib": 64,
    }
    defs = [SettingDef(key, "int", default, None) for key, default in defaults.items()]
    defs.append(
        SettingDef("inbox.freshness", "enum", "fresh_with_fallback", None, INBOX_FRESHNESS_CHOICES)
    )
    return defs


def person_switch_key_of(name: str) -> str:
    """The key of the person-names switch of ``name`` (ADR 0080), whether it exists or not."""
    return f"integrations.{name}.show_person_names"


def _images() -> list[SettingDef]:
    """ADR 0078: the picture cache's budget, time to live and per-integration share."""
    defaults = {
        "images.cache_budget_mib": 200,
        "images.cache_ttl_days": 7,
        "images.cache_share_percent": 50,
    }
    return [SettingDef(key, "int", default, None) for key, default in defaults.items()]


_DEFS: list[SettingDef] = [
    SettingDef("general.display_name", "str", "Labelyard", None),
    SettingDef("general.language", "enum", "en", None, choices=("en", "de")),
    SettingDef("general.time_zone", "str", "UTC", None),
    # D4: shown read-only, always taken from the environment.
    SettingDef("general.public_url", "url", "", "public_url"),
    *_integration("snipeit", secrets=(("api_key", "snipeit_api_key"),), web=True),
    # ADR 0080 (milestone decision D10): person names are hidden unless an admin turns this on.
    # Only an integration whose plugin declares a person fact has one (``person_switch_key``).
    SettingDef(person_switch_key_of("snipeit"), "bool", False, None),
    *_integration("grocy", secrets=(("api_key", "grocy_api_key"),), web=True),
    # ADR 0080: a chore's assigned user is a person (maintainer decision 2026-12-22).
    SettingDef(person_switch_key_of("grocy"), "bool", False, None),
    *_grocy_label(),
    *_integration(
        "spoolman",
        secrets=(("password", "spoolman_password"), ("header_value", "spoolman_header_value")),
        web=True,
    ),
    *_spoolman_auth(),
    *_spoolman_label(),
    *_integration("kept", secrets=(("token", "kept_token"),), web=True),
    *_kept_label(),
    *_kept_webhook(),
    *_integration("paperless", secrets=(("token", "paperless_token"),)),
    *_paperless_asn(),
    # #405: one deadline over the lookups of a batch, sheet print or render check.
    SettingDef(
        "integrations.lookup_batch_deadline_s",
        "float",
        DEFAULT_LOOKUP_BATCH_DEADLINE_S,
        "lookup_batch_deadline_s",
    ),
    SettingDef("access.webhook_api_key", "secret", "", "webhook_api_key"),
    SettingDef("jobs.retention_days", "int", 30, "job_retention_days"),
    # #405: page renders at once (2 to 16); applies once no render holds a slot.
    SettingDef(
        "render.max_concurrent", "int", DEFAULT_MAX_CONCURRENT_RENDERS, "render_max_concurrent"
    ),
    # #204: caps on active sheets (1 to 10000), checked when a sheet is created.
    SettingDef("sheets.max_active", "int", DEFAULT_MAX_ACTIVE, None),
    SettingDef("sheets.max_active_per_type", "int", DEFAULT_MAX_ACTIVE_PER_TYPE, None),
    # 1.9.0 P3 (spec 6.4): the server-side print inbox. No environment variables.
    *_inbox(),
    *_images(),
]

SETTINGS: dict[str, SettingDef] = {d.key: d for d in _DEFS}

# Settings that are always locked, whatever the environment says (the field is required).
ALWAYS_LOCKED: frozenset[str] = frozenset({"general.public_url"})

INTEGRATIONS: tuple[str, ...] = ("snipeit", "grocy", "spoolman", "kept", "paperless")


def person_switch_key(app: str) -> str | None:
    """The setting that shows ``app``'s person names (ADR 0080); ``None`` when it has none.

    Only an integration whose plugin declares a person fact has the switch; the person-names
    guard (``tests/integration/api/test_person_names_guard.py``) fails when a plugin returns a
    person fact without one.
    """
    key = person_switch_key_of(app)
    return key if key in SETTINGS else None


def integration_url_key(name: str) -> str:
    return f"integrations.{name}.url"


def integration_secret_keys(name: str) -> tuple[str, ...]:
    """Every secret setting key of an integration, in registry order; empty when it has none."""
    prefix = f"integrations.{name}."
    return tuple(k for k, d in SETTINGS.items() if d.kind == "secret" and k.startswith(prefix))


def integration_active_secret_keys(name: str, values: Mapping[str, Any]) -> tuple[str, ...]:
    """The secrets that are sent with a request, given the effective ``values``.

    Spoolman sends one secret at most, chosen by its auth mode; every other integration sends
    all of its secrets.
    """
    if name != "spoolman":
        return integration_secret_keys(name)
    mode = values.get(SPOOLMAN_AUTH_MODE_KEY, SETTINGS[SPOOLMAN_AUTH_MODE_KEY].default)
    if mode == "basic":
        return (SPOOLMAN_PASSWORD_KEY,)
    if mode == "header":
        return (SPOOLMAN_HEADER_VALUE_KEY,)
    return ()
