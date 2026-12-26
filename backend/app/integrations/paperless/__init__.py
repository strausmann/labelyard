# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Paperless-ngx: the read client of the ASN label job (1.9.0 P4, #151).

Paperless is not a lookup plugin (no lookup, search or item page): the hub only reads the
archive serial numbers of the documents, to know which numbers a new label may carry.
"""
