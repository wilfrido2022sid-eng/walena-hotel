from django import forms

from .models import Hotel


class HotelConfiguracionForm(forms.ModelForm):
    class Meta:
        model = Hotel
        fields = (
            'nombre',
            'direccion',
            'telefono',
            'correo',
            'horario_checkin',
            'horario_checkout',
        )
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control'}),
            'direccion': forms.TextInput(attrs={'class': 'form-control'}),
            'telefono': forms.TextInput(attrs={'class': 'form-control'}),
            'correo': forms.EmailInput(attrs={'class': 'form-control'}),
            'horario_checkin': forms.TimeInput(
                format='%H:%M',
                attrs={'class': 'form-control', 'type': 'time'},
            ),
            'horario_checkout': forms.TimeInput(
                format='%H:%M',
                attrs={'class': 'form-control', 'type': 'time'},
            ),
        }
