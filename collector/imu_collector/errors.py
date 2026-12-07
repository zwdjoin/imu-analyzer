"""Typed errors presented as concise CLI diagnostics."""


class CollectorError(Exception):
    """Base class for expected, user-actionable Collector failures."""


class ConfigurationError(CollectorError):
    """Invalid or unreadable JSON configuration."""


class DiscoveryError(CollectorError):
    """IIO sysfs root or device inventory cannot be read."""


class SelectionError(CollectorError):
    """Requested sensor/device is absent or ambiguous."""


class CaptureError(CollectorError):
    """Capture or output could not be completed safely."""
