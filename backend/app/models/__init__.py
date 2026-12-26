# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Model package — re-exports all SQLModel table classes.

Every class listed here is registered with SQLModel.metadata, which is
required for Alembic autogenerate to detect schema changes.
"""

from app.models.api_key import ApiKey
from app.models.app_setting import AppSetting
from app.models.asn import AsnPrefixConfirmation, AsnReservation, AsnSeries, PaperlessConnection
from app.models.backing_design import BackingDesign
from app.models.calibration_run import (
    CalibrationCheckSheet,
    CalibrationCheckSheetPass,
    CalibrationHistory,
    CalibrationRun,
    CalibrationRunCounter,
)
from app.models.inbox import (
    InboxIdempotency,
    InboxImage,
    InboxItem,
    InboxRefresh,
    InboxRefreshItem,
    InboxState,
)
from app.models.job import Job, JobState
from app.models.preprint_preset import PreprintPreset
from app.models.preset import Preset
from app.models.print_batch import PrintBatch
from app.models.printer import Printer, PrinterAudit
from app.models.printer_calibration import PrinterCalibration
from app.models.printer_identity import PrinterIdentity
from app.models.printer_roll import PrinterRoll
from app.models.printer_state import PrinterState
from app.models.printer_status_cache import PrinterStatusCache
from app.models.printer_tray import PrinterTray
from app.models.printer_tray_loading import PrinterTrayLoading
from app.models.rules import IntegrationPrintDefault, PrintRule
from app.models.sheet import (
    Sheet,
    SheetCell,
    SheetIdCounter,
    SheetType,
    SheetTypeVersion,
    SheetWriteLock,
)
from app.models.sheet_type_log import SheetTypeLog
from app.models.ui_session import UiSession
from app.models.webhook_call import WebhookCall

__all__ = [
    "ApiKey",
    "AppSetting",
    "AsnPrefixConfirmation",
    "AsnReservation",
    "AsnSeries",
    "BackingDesign",
    "CalibrationCheckSheet",
    "CalibrationCheckSheetPass",
    "CalibrationHistory",
    "CalibrationRun",
    "CalibrationRunCounter",
    "InboxIdempotency",
    "InboxImage",
    "InboxItem",
    "InboxRefresh",
    "InboxRefreshItem",
    "InboxState",
    "IntegrationPrintDefault",
    "Job",
    "JobState",
    "PaperlessConnection",
    "PreprintPreset",
    "Preset",
    "PrintBatch",
    "PrintRule",
    "Printer",
    "PrinterAudit",
    "PrinterCalibration",
    "PrinterIdentity",
    "PrinterRoll",
    "PrinterState",
    "PrinterStatusCache",
    "PrinterTray",
    "PrinterTrayLoading",
    "Sheet",
    "SheetCell",
    "SheetIdCounter",
    "SheetType",
    "SheetTypeLog",
    "SheetTypeVersion",
    "SheetWriteLock",
    "UiSession",
    "WebhookCall",
]
