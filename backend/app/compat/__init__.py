# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Workarounds for defects of third-party libraries, each with its upstream issue and a guard test.

Nothing here may import the application's settings or its engine: Alembic's ``env.py`` imports
this package when ``alembic upgrade`` runs without a configured hub.
"""
