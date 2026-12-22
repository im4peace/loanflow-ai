"""Untrusted-document handling: validation, PDF text extraction, classification, field extraction.

Everything here treats file content as hostile data. Nothing in this package performs I/O,
imports a network library, or can influence a decision: it only produces structured evidence.
"""
