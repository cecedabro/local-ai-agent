"""The one error that every shared tool raises."""


class ToolError(Exception):
    """A tool could not do its job. The message is short and safe to show to the model and to a person."""
