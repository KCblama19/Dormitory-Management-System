from django import forms


class TimezoneSelect(forms.Select):
    """Opt in to the shared picker while keeping a native select fallback."""

    def __init__(self):
        super().__init__(attrs={"data-timezone-picker": ""})


class StyledFormMixin:
    """
    Applies consistent Bootstrap-compatible CSS classes to form fields.

    This keeps presentation concerns out of individual forms while still
    allowing individual forms to customize widgets where necessary.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        for name, field in self.fields.items():
            widget = field.widget

            if isinstance(widget, forms.CheckboxInput):
                widget.attrs.setdefault("class", "form-check-input")

            elif isinstance(widget, forms.Select):
                existing = widget.attrs.get("class", "")
                widget.attrs["class"] = f"{existing} form-select".strip()
                if isinstance(field, forms.ModelChoiceField) and field.empty_label == "---------":
                    label = field.label or name.replace("_", " ")
                    field.empty_label = f"Select {str(label).lower()}" if field.required else "None"

            elif not isinstance(widget, forms.RadioSelect):
                existing = widget.attrs.get("class", "")
                widget.attrs["class"] = f"{existing} form-control".strip()


class OperationForm(StyledFormMixin, forms.Form):
    """
    Base form for domain operations.

    Operation forms validate user input only. The corresponding service
    remains responsible for performing the actual business operation.
    """

    pass
