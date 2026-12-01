"""Vistas propias del área de administración del hotel."""

import csv
import logging
from datetime import date
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.hashers import make_password
from django.db import IntegrityError, transaction
from django.db.models import Count, Q, Sum
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from .decorators import requiere_rol
from .models import (
    Acompanante, Factura, FacturaDetalle, FacturaPago, Habitacion, Hotel,
    Huesped, Pago, Reserva, Servicio, ServicioReserva, TipoHabitacion, Usuario,
)
from .views import (
    _calcular_cuenta_checkout, _datos_acompanantes_post,
    _habitacion_admite_fechas, _parse_cop, enviar_factura_al_huesped,
)

logger = logging.getLogger(__name__)


def _admin_contexto(request, active, title, eyebrow, subtitle, **extra):
    contexto = {
        'admin_active': active,
        'page_title': title,
        'page_eyebrow': eyebrow,
        'page_subtitle': subtitle,
    }
    destino_por_seccion = {
        'rooms': 'admin_habitaciones', 'users': 'admin_usuarios',
        'reservations': 'admin_reservas', 'guests': 'admin_huespedes',
        'catalog': 'admin_catalogo', 'finance': 'admin_finanzas',
        'reports': 'admin_reportes', 'data': 'admin_control_datos',
    }
    if active in destino_por_seccion:
        contexto['cancel_url'] = reverse(destino_por_seccion[active])
    contexto.update(extra)
    return contexto


def _form_admin(model, *, fields='__all__', exclude=None):
    clase = forms.modelform_factory(model, fields=fields, exclude=exclude)
    originales_init = clase.__init__

    def init_con_estilo(self, *args, **kwargs):
        originales_init(self, *args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            clases = widget.attrs.get('class', '').split()
            if isinstance(widget, (forms.CheckboxInput, forms.RadioSelect)):
                clases.append('form-check-input')
            elif isinstance(widget, (forms.Select, forms.SelectMultiple)):
                clases.append('form-select')
            else:
                clases.append('form-control')
            widget.attrs['class'] = ' '.join(dict.fromkeys(clases))
            if isinstance(widget, forms.Textarea):
                widget.attrs.setdefault('rows', 3)

    clase.__init__ = init_con_estilo
    return clase


def _sincronizar_pagos_factura(reserva):
    factura = Factura.objects.filter(reserva=reserva).first()
    if not factura:
        return
    pagos = list(Pago.objects.filter(reserva=reserva).order_by('fecha_pago', 'id'))
    FacturaPago.objects.filter(factura=factura).delete()
    FacturaPago.objects.bulk_create([
        FacturaPago(
            factura=factura, pago_origen_id=pago.pk, monto=pago.monto,
            metodo_pago=pago.metodo_pago, fecha_pago=pago.fecha_pago,
        ) for pago in pagos
    ])
    factura.total_pagado = sum((pago.monto for pago in pagos), Decimal('0.00'))
    factura.saldo_final = max(Decimal('0.00'), factura.total - factura.total_pagado)
    factura.save(update_fields=['total_pagado', 'saldo_final'])


class AdminUsuarioForm(forms.ModelForm):
    contrasena = forms.CharField(
        label='Contraseña', required=False, strip=False,
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'autocomplete': 'new-password'}),
        help_text='Al editar, déjala vacía para conservar la contraseña actual.',
    )

    class Meta:
        model = Usuario
        fields = ('nombres', 'apellidos', 'correo', 'huesped', 'rol', 'activo')
        widgets = {
            'nombres': forms.TextInput(attrs={'class': 'form-control'}),
            'apellidos': forms.TextInput(attrs={'class': 'form-control'}),
            'correo': forms.EmailInput(attrs={'class': 'form-control'}),
            'huesped': forms.Select(attrs={'class': 'form-select'}),
            'rol': forms.Select(attrs={'class': 'form-select'}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['rol'].choices = [
            ('ADMIN_GERENTE', 'Administrador / Gerente'),
            ('RECEPCIONISTA', 'Recepcionista'),
            ('CLIENTE', 'Cliente'),
        ]
        if not self.instance.pk:
            self.fields['contrasena'].required = True

    def clean_correo(self):
        correo = self.cleaned_data['correo'].strip().lower()
        existentes = Usuario.objects.filter(correo__iexact=correo)
        if self.instance.pk:
            existentes = existentes.exclude(pk=self.instance.pk)
        if existentes.exists():
            raise forms.ValidationError('Ya existe una cuenta con este correo.')
        return correo

    def clean_contrasena(self):
        valor = self.cleaned_data.get('contrasena', '')
        if valor and (len(valor) < 6 or len(valor) > 128):
            raise forms.ValidationError('Usa entre 6 y 128 caracteres.')
        return valor

    def save(self, commit=True):
        usuario = super().save(commit=False)
        clave = self.cleaned_data.get('contrasena')
        if clave:
            usuario.contrasena = make_password(clave)
            if usuario.pk:
                usuario.version_sesion += 1
        if commit:
            usuario.save()
        return usuario


MODELOS_ADMIN = {
    'hotel': (Hotel, 'Hoteles y establecimientos'),
    'usuario': (Usuario, 'Usuarios y accesos'),
    'tipo_habitacion': (TipoHabitacion, 'Tipos de habitación'),
    'habitacion': (Habitacion, 'Habitaciones'),
    'huesped': (Huesped, 'Huéspedes'),
    'reserva': (Reserva, 'Reservas'),
    'servicio': (Servicio, 'Servicios'),
    'servicio_reserva': (ServicioReserva, 'Servicios de reservas'),
    'pago': (Pago, 'Pagos'),
    'factura': (Factura, 'Facturas'),
    'factura_detalle': (FacturaDetalle, 'Detalles de factura'),
    'factura_pago': (FacturaPago, 'Pagos de facturas'),
    'acompanante': (Acompanante, 'Acompañantes'),
}


@requiere_rol('ADMIN_GERENTE')
def habitaciones(request):
    consulta = Habitacion.objects.select_related('hotel', 'tipo').order_by('piso', 'posicion', 'numero')
    busqueda = request.GET.get('q', '').strip()
    if busqueda:
        filtros = (
            Q(numero__icontains=busqueda) | Q(tipo__nombre__icontains=busqueda) |
            Q(hotel__nombre__icontains=busqueda)
        )
        if busqueda.isdigit():
            filtros |= Q(piso=int(busqueda))
        consulta = consulta.filter(filtros)
    grupos = []
    for piso in sorted({item.piso for item in consulta}):
        elementos = [item for item in consulta if item.piso == piso]
        grupos.append({'piso': piso, 'habitaciones': elementos})
    return render(request, 'administracion/habitaciones.html', _admin_contexto(
        request, 'rooms', 'Habitaciones y estructura', 'INVENTARIO DEL HOTEL',
        'Organiza el inventario por piso y administra estado, tipo y orden de cada habitación.',
        grupos_piso=grupos, busqueda=busqueda, total_habitaciones=consulta.count(),
        disponibles=Habitacion.objects.filter(estado='DISPONIBLE').count(),
        pisos=Habitacion.objects.values('piso').distinct().count(),
    ))


@requiere_rol('ADMIN_GERENTE')
def formulario_habitacion(request, habitacion_id=None):
    instancia = get_object_or_404(Habitacion, pk=habitacion_id) if habitacion_id else None
    formulario_clase = _form_admin(Habitacion)
    if request.method == 'POST':
        formulario = formulario_clase(request.POST, instance=instancia)
        if formulario.is_valid():
            habitacion = formulario.save()
            messages.success(request, f'La habitación {habitacion.numero} quedó guardada.')
            return redirect('admin_habitaciones')
    else:
        formulario = formulario_clase(instance=instancia)
        hotel = Hotel.objects.order_by('id').first()
        if hotel and 'hotel' in formulario.fields and not instancia:
            formulario.fields['hotel'].initial = hotel
    return render(request, 'administracion/formulario_habitacion.html', _admin_contexto(
        request, 'rooms', 'Editar habitación' if instancia else 'Añadir habitación',
        'ESTRUCTURA DEL ALOJAMIENTO', 'Define el piso, la posición y el estado operativo.',
        formulario=formulario, objeto=instancia,
    ))


@requiere_rol('ADMIN_GERENTE')
def usuarios(request):
    busqueda = request.GET.get('q', '').strip()
    consulta = Usuario.objects.all().order_by('-activo', 'apellidos', 'nombres')
    if busqueda:
        consulta = consulta.filter(
            Q(nombres__icontains=busqueda) | Q(apellidos__icontains=busqueda) |
            Q(correo__icontains=busqueda) | Q(rol__icontains=busqueda)
        )
    return render(request, 'administracion/usuarios.html', _admin_contexto(
        request, 'users', 'Usuarios y accesos', 'PERSONAL Y SEGURIDAD',
        'Administra cuentas, roles, contraseñas y estado de acceso del personal.',
        usuarios=consulta, busqueda=busqueda, total_usuarios=Usuario.objects.count(),
        usuarios_activos=Usuario.objects.filter(activo=True).count(),
    ))


@requiere_rol('ADMIN_GERENTE')
def formulario_usuario(request, usuario_id=None):
    instancia = get_object_or_404(Usuario, pk=usuario_id) if usuario_id else None
    if request.method == 'POST':
        formulario = AdminUsuarioForm(request.POST, instance=instancia)
        if formulario.is_valid():
            if instancia and instancia.pk == request.session.get('usuario_id') and not formulario.cleaned_data['activo']:
                formulario.add_error('activo', 'No puedes desactivar tu propia cuenta mientras estás dentro del panel.')
            else:
                usuario = formulario.save()
                messages.success(request, f'La cuenta de {usuario.nombres} quedó guardada.')
                if usuario.pk == request.session.get('usuario_id') and formulario.cleaned_data.get('contrasena'):
                    request.session.flush()
                    messages.info(request, 'La contraseña se actualizó. Inicia sesión de nuevo con la nueva clave.')
                    return redirect('login')
                return redirect('admin_usuarios')
    else:
        formulario = AdminUsuarioForm(instance=instancia)
    return render(request, 'administracion/formulario_usuario.html', _admin_contexto(
        request, 'users', 'Editar usuario' if instancia else 'Crear usuario',
        'CUENTAS Y PERMISOS', 'Asigna un rol y controla el acceso del personal.',
        formulario=formulario, objeto=instancia,
    ))


@require_POST
@requiere_rol('ADMIN_GERENTE')
def cambiar_estado_usuario(request, usuario_id):
    usuario = get_object_or_404(Usuario, pk=usuario_id)
    if usuario.pk == request.session.get('usuario_id'):
        messages.error(request, 'No puedes desactivar tu propia cuenta durante esta sesión.')
    else:
        usuario.activo = not usuario.activo
        usuario.version_sesion += 1
        usuario.save(update_fields=['activo', 'version_sesion'])
        messages.success(request, f'La cuenta quedó {"activa" if usuario.activo else "inactiva"}.')
    return redirect('admin_usuarios')


@requiere_rol('ADMIN_GERENTE')
def reservas(request):
    consulta = Reserva.objects.select_related('huesped', 'habitacion', 'habitacion__tipo').order_by('-fecha_creacion', '-id')
    busqueda = request.GET.get('q', '').strip()
    estado = request.GET.get('estado', '').strip()
    if busqueda:
        filtros = (
            Q(huesped__nombres__icontains=busqueda) | Q(huesped__apellidos__icontains=busqueda) |
            Q(huesped__numero_documento__icontains=busqueda) | Q(habitacion__numero__icontains=busqueda)
        )
        if busqueda.isdigit():
            filtros |= Q(pk=int(busqueda))
        consulta = consulta.filter(
            filtros
        )
    estados_validos = {opcion[0] for opcion in Reserva.ESTADOS_RESERVA}
    if estado in estados_validos:
        consulta = consulta.filter(estado=estado)
    return render(request, 'administracion/reservas.html', _admin_contexto(
        request, 'reservations', 'Reservas y operación', 'OPERACIÓN DEL HOTEL',
        'Controla el ciclo de estancia, los cargos y los datos de cada reserva.',
        reservas=consulta, busqueda=busqueda, estado=estado,
        estados=Reserva.ESTADOS_RESERVA, total_reservas=Reserva.objects.count(),
        activas=Reserva.objects.filter(estado__in=('PENDIENTE', 'CONFIRMADA', 'CHECKIN')).count(),
    ))


@requiere_rol('ADMIN_GERENTE')
def formulario_reserva(request, reserva_id=None):
    instancia = get_object_or_404(Reserva, pk=reserva_id) if reserva_id else None
    formulario_clase = _form_admin(Reserva)
    if request.method == 'POST':
        formulario = formulario_clase(request.POST, instance=instancia)
        formulario.fields['estado'].disabled = True
        if formulario.is_valid():
            reserva = formulario.save(commit=False)
            if instancia and instancia.estado == 'CHECKIN' and reserva.habitacion_id != instancia.habitacion_id:
                formulario.add_error('habitacion', 'No cambies la habitación mientras la estancia está abierta. Registra primero el check-out.')
            elif reserva.fecha_salida <= reserva.fecha_entrada:
                formulario.add_error('fecha_salida', 'La salida debe ser posterior a la fecha de entrada.')
            elif reserva.num_adultos + reserva.num_ninos != reserva.num_huespedes:
                formulario.add_error('num_huespedes', 'El total debe coincidir con adultos más niños.')
            elif reserva.num_huespedes > reserva.habitacion.tipo.capacidad:
                formulario.add_error('num_huespedes', 'La cantidad supera la capacidad de la habitación.')
            else:
                solapadas = Reserva.objects.filter(
                    habitacion=reserva.habitacion,
                    estado__in=('CONFIRMADA', 'CHECKIN'),
                    fecha_entrada__lt=reserva.fecha_salida,
                    fecha_salida__gt=reserva.fecha_entrada,
                )
                if instancia:
                    solapadas = solapadas.exclude(pk=instancia.pk)
                if reserva.estado in ('CONFIRMADA', 'CHECKIN') and solapadas.exists():
                    formulario.add_error('habitacion', 'La habitación ya tiene una estancia que coincide con esas fechas.')
                else:
                    if reserva.valor_total <= 0:
                        reserva.valor_total = reserva.calcular_alojamiento()
                    reserva.save()
                    formulario.save_m2m()
                    if reserva.estado == 'CHECKIN':
                        reserva.habitacion.estado = 'OCUPADA'
                        reserva.habitacion.save(update_fields=['estado', 'codigo_color'])
                    messages.success(request, f'La reserva #{reserva.pk} quedó guardada.')
                    return redirect('admin_reservas')
    else:
        formulario = formulario_clase(instance=instancia)
        formulario.fields['estado'].disabled = True
    return render(request, 'administracion/formulario_reserva.html', _admin_contexto(
        request, 'reservations', 'Editar reserva' if instancia else 'Crear reserva',
        'GESTIÓN DE ESTANCIAS', 'Mantén las fechas, habitación, huéspedes, estado y valor coherentes.',
        formulario=formulario, objeto=instancia,
    ))


@requiere_rol('ADMIN_GERENTE')
def checkin_reserva(request, reserva_id):
    reserva = get_object_or_404(Reserva.objects.select_related('huesped', 'habitacion__tipo'), pk=reserva_id)
    hoy = timezone.localdate()
    if reserva.estado != 'CONFIRMADA' or not (reserva.fecha_entrada <= hoy < reserva.fecha_salida):
        messages.error(request, 'El check-in requiere una reserva confirmada y que la fecha actual esté dentro de la estancia.')
        return redirect('admin_reservas')
    contexto = {'reserva': reserva, 'huesped': reserva.huesped, 'habitacion': reserva.habitacion, 'form_data': request.POST if request.method == 'POST' else None}
    if request.method == 'POST':
        campos = ('tipo_documento', 'numero_documento', 'nombres', 'apellidos', 'telefono')
        datos = {campo: request.POST.get(campo, '').strip() for campo in campos}
        if not all(datos.values()):
            messages.error(request, 'Completa los datos obligatorios del huésped principal.')
            return render(request, 'administracion/checkin.html', _admin_contexto(
                request, 'reservations', 'Check-in de reserva', 'REGISTRO DE LLEGADA',
                'Confirma la identidad de los ocupantes y registra el ingreso.', **contexto,
                tipos_documento=Huesped.TIPOS_DOC, metodos_pago=Pago.METODOS,
            ))
        documentos_validos = {valor for valor, _ in Huesped.TIPOS_DOC}
        correo_principal = request.POST.get('correo', '').strip()
        if datos['tipo_documento'] not in documentos_validos:
            messages.error(request, 'Selecciona un tipo de documento válido para el huésped principal.')
            return render(request, 'administracion/checkin.html', _admin_contexto(
                request, 'reservations', 'Check-in de reserva', 'REGISTRO DE LLEGADA',
                'Confirma la identidad de los ocupantes y registra el ingreso.', **contexto,
                tipos_documento=Huesped.TIPOS_DOC, metodos_pago=Pago.METODOS,
            ))
        if Huesped.objects.filter(numero_documento=datos['numero_documento']).exclude(pk=reserva.huesped_id).exists():
            messages.error(request, 'El número de documento ya pertenece a otro perfil de huésped.')
            return render(request, 'administracion/checkin.html', _admin_contexto(
                request, 'reservations', 'Check-in de reserva', 'REGISTRO DE LLEGADA',
                'Confirma la identidad de los ocupantes y registra el ingreso.', **contexto,
                tipos_documento=Huesped.TIPOS_DOC, metodos_pago=Pago.METODOS,
            ))
        if correo_principal:
            try:
                validate_email(correo_principal)
            except ValidationError:
                messages.error(request, 'Escribe un correo electrónico válido para el huésped principal.')
                return render(request, 'administracion/checkin.html', _admin_contexto(
                    request, 'reservations', 'Check-in de reserva', 'REGISTRO DE LLEGADA',
                    'Confirma la identidad de los ocupantes y registra el ingreso.', **contexto,
                    tipos_documento=Huesped.TIPOS_DOC, metodos_pago=Pago.METODOS,
                ))
        try:
            adultos = int(request.POST.get('num_adultos', reserva.num_adultos))
            ninos = int(request.POST.get('num_ninos', reserva.num_ninos))
            cantidad = adultos + ninos
            anticipo = _parse_cop(request.POST.get('monto_anticipo', '0'))
            metodo = request.POST.get('metodo_pago', 'EFECTIVO')
            acompanantes, errores = _datos_acompanantes_post(request, cantidad)
            documentos = [datos['numero_documento']] + [item['numero_documento'] for item in acompanantes]
            if adultos < 1 or ninos < 0 or cantidad > reserva.habitacion.tipo.capacidad:
                raise ValueError('La cantidad de ocupantes no es válida para esta habitación.')
            if errores or len(documentos) != len(set(documentos)):
                raise ValueError('Revisa los documentos y datos de los acompañantes.')
            if not anticipo.is_finite() or anticipo < 0 or anticipo > Decimal('99999999.99'):
                raise ValueError('El anticipo debe ser un monto válido.')
            if anticipo > 0 and metodo not in dict(Pago.METODOS):
                raise ValueError('Selecciona un medio de pago válido.')
        except (ValueError, ArithmeticError) as error:
            messages.error(request, str(error) or 'Revisa los ocupantes, el anticipo y el medio de pago.')
            return render(request, 'administracion/checkin.html', _admin_contexto(
                request, 'reservations', 'Check-in de reserva', 'REGISTRO DE LLEGADA',
                'Confirma la identidad de los ocupantes y registra el ingreso.', **contexto,
                tipos_documento=Huesped.TIPOS_DOC, metodos_pago=Pago.METODOS,
            ))
        with transaction.atomic():
            reserva = Reserva.objects.select_for_update().select_related('huesped', 'habitacion__tipo').get(pk=reserva_id)
            habitacion = Habitacion.objects.select_for_update().get(pk=reserva.habitacion_id)
            if (
                reserva.estado != 'CONFIRMADA' or habitacion.estado != 'DISPONIBLE'
                or not (reserva.fecha_entrada <= timezone.localdate() < reserva.fecha_salida)
                or not _habitacion_admite_fechas(habitacion, reserva.fecha_entrada, reserva.fecha_salida, excluir_reserva_id=reserva.pk)
            ):
                messages.error(request, 'La reserva o la habitación cambió de estado. Revisa la disponibilidad antes de continuar.')
                return redirect('admin_reservas')
            huesped = reserva.huesped
            for campo, valor in datos.items():
                setattr(huesped, campo, valor)
            huesped.correo = request.POST.get('correo', '').strip()
            huesped.nacionalidad = request.POST.get('nacionalidad', 'Colombiana').strip() or 'Colombiana'
            huesped.save()
            reserva.num_huespedes = cantidad
            reserva.num_adultos = adultos
            reserva.num_ninos = ninos
            reserva.valor_total = reserva.calcular_alojamiento()
            reserva.estado = 'CHECKIN'
            reserva.save(update_fields=['num_huespedes', 'num_adultos', 'num_ninos', 'valor_total', 'estado'])
            reserva.acompanantes.all().delete()
            for acompanante in acompanantes:
                Acompanante.objects.create(reserva=reserva, **acompanante)
            if anticipo > 0:
                Pago.objects.create(reserva=reserva, monto=anticipo, metodo_pago=metodo)
            habitacion.estado = 'OCUPADA'
            habitacion.save(update_fields=['estado', 'codigo_color'])
        messages.success(request, f'Check-in completado. La habitación {habitacion.numero} quedó ocupada.')
        return redirect('admin_reservas')
    return render(request, 'administracion/checkin.html', _admin_contexto(
        request, 'reservations', 'Check-in de reserva', 'REGISTRO DE LLEGADA',
        'Confirma la identidad de los ocupantes y registra el ingreso.', **contexto,
        tipos_documento=Huesped.TIPOS_DOC, metodos_pago=Pago.METODOS,
    ))


@requiere_rol('ADMIN_GERENTE')
def checkout_reserva(request, reserva_id):
    reserva = get_object_or_404(Reserva.objects.select_related('huesped', 'habitacion__tipo'), pk=reserva_id)
    if reserva.estado != 'CHECKIN':
        messages.error(request, 'Solo se puede cerrar una reserva que tenga huéspedes en casa.')
        return redirect('admin_reservas')
    contexto, calculos = _calcular_cuenta_checkout(reserva)
    if request.method == 'POST':
        try:
            monto = Decimal(request.POST.get('monto_pago', '0').strip() or '0')
            metodo = request.POST.get('metodo_pago', 'EFECTIVO')
            if not monto.is_finite() or monto < 0 or monto > Decimal('99999999.99') or monto != monto.quantize(Decimal('0.01')):
                raise ValueError('Escribe un monto válido con máximo dos decimales.')
            if monto != calculos['saldo_pendiente']:
                raise ValueError('Para terminar la estancia, registra exactamente el saldo pendiente mostrado.')
            if monto > 0 and metodo not in dict(Pago.METODOS):
                raise ValueError('Selecciona un medio de pago válido.')
        except (ValueError, ArithmeticError) as error:
            messages.error(request, str(error) or 'Revisa el monto y el medio de pago.')
            return render(request, 'administracion/checkout.html', _admin_contexto(
                request, 'reservations', 'Check-out de reserva', 'CIERRE DE ESTANCIA',
                'Revisa los cargos y registra el saldo para cerrar la cuenta.', **contexto,
                metodos_pago=Pago.METODOS,
            ))
        with transaction.atomic():
            reserva = Reserva.objects.select_for_update().select_related('huesped', 'habitacion__tipo').get(pk=reserva_id)
            habitacion = Habitacion.objects.select_for_update().get(pk=reserva.habitacion_id)
            if reserva.estado != 'CHECKIN' or habitacion.estado != 'OCUPADA':
                messages.error(request, 'No se puede cerrar la estancia porque cambió el estado de la reserva o habitación.')
                return redirect('admin_reservas')
            contexto, calculos = _calcular_cuenta_checkout(reserva, timezone.localtime(), bloquear=True)
            if monto != calculos['saldo_pendiente']:
                messages.error(request, 'El saldo cambió mientras se procesaba la operación. Revisa de nuevo la cuenta.')
                return redirect('admin_checkout_reserva', reserva_id=reserva.pk)
            if monto > 0:
                Pago.objects.create(reserva=reserva, monto=monto, metodo_pago=metodo)
            reserva.cargo_tardio = calculos['cargo_tardio']
            reserva.valor_total = calculos['total_general']
            reserva.estado = 'CHECKOUT'
            reserva.save(update_fields=['cargo_tardio', 'valor_total', 'estado'])
            habitacion.estado = 'EN_ASEO'
            habitacion.save(update_fields=['estado', 'codigo_color'])
            factura, _ = Factura.objects.update_or_create(reserva=reserva, defaults={
                'numero': f'WAL-{reserva.id:06d}',
                'huesped_nombre': f'{reserva.huesped.nombres} {reserva.huesped.apellidos}'.strip(),
                'huesped_tipo_documento': reserva.huesped.tipo_documento,
                'huesped_numero_documento': reserva.huesped.numero_documento,
                'huesped_correo': reserva.huesped.correo,
                'habitacion_numero': reserva.habitacion.numero,
                'habitacion_nombre': reserva.habitacion.tipo.nombre,
                'habitacion_piso': reserva.habitacion.piso,
                'fecha_entrada': reserva.fecha_entrada,
                'fecha_salida': reserva.fecha_salida,
                'noches_reservadas': reserva.calcular_noches(),
                'noches_adicionales': calculos['noches_facturadas'] - reserva.calcular_noches(),
                'noches_facturadas': calculos['noches_facturadas'],
                'total_alojamiento': calculos['total_alojamiento'],
                'total_servicios': calculos['total_servicios'],
                'cargo_tardio': calculos['cargo_tardio'],
                'total_pagado': calculos['total_pagos'] + monto,
                'total': calculos['total_general'],
                'saldo_final': max(Decimal('0.00'), calculos['total_general'] - calculos['total_pagos'] - monto),
                'email_enviado_at': None,
            })
            FacturaDetalle.objects.filter(factura=factura).delete()
            FacturaPago.objects.filter(factura=factura).delete()
            detalles = []
            noches = calculos['noches_facturadas']
            if calculos['total_alojamiento'] > 0:
                detalles.append(FacturaDetalle(
                    factura=factura, tipo='ALOJAMIENTO',
                    descripcion=f'Alojamiento en {reserva.habitacion.tipo.nombre} #{reserva.habitacion.numero} — {noches} noche(s)',
                    cantidad=noches, precio_unitario=calculos['total_alojamiento'] / Decimal(noches),
                    subtotal=calculos['total_alojamiento'],
                ))
            detalles.extend(FacturaDetalle(
                factura=factura, tipo='SERVICIO',
                descripcion=f'{servicio.servicio.nombre} (x{servicio.cantidad})',
                cantidad=servicio.cantidad, precio_unitario=servicio.precio_unitario,
                subtotal=servicio.subtotal,
            ) for servicio in contexto['servicios'])
            if calculos['cargo_tardio'] > 0:
                detalles.append(FacturaDetalle(
                    factura=factura, tipo='RECARGO', descripcion='Recargo por salida tardía',
                    cantidad=1, precio_unitario=calculos['cargo_tardio'], subtotal=calculos['cargo_tardio'],
                ))
            FacturaDetalle.objects.bulk_create(detalles)
            FacturaPago.objects.bulk_create([
                FacturaPago(factura=factura, pago_origen_id=pago.id, monto=pago.monto,
                            metodo_pago=pago.metodo_pago, fecha_pago=pago.fecha_pago)
                for pago in Pago.objects.filter(reserva=reserva).order_by('fecha_pago')
            ])
        try:
            enviar_factura_al_huesped(factura)
            factura.email_enviado_at = timezone.now()
            factura.save(update_fields=['email_enviado_at'])
            messages.success(request, f'Check-out completado y factura {factura.numero} enviada al huésped.')
        except Exception:
            logger.exception('No se pudo enviar la factura %s desde administración.', factura.numero)
            messages.warning(request, 'Check-out completado. El correo no se pudo enviar; la factura está en Pagos y facturas.')
        return redirect('admin_finanzas')
    return render(request, 'administracion/checkout.html', _admin_contexto(
        request, 'reservations', 'Check-out de reserva', 'CIERRE DE ESTANCIA',
        'Revisa los cargos y registra el saldo para cerrar la cuenta.', **contexto,
        metodos_pago=Pago.METODOS,
    ))


@requiere_rol('ADMIN_GERENTE')
def eliminar_usuario(request, usuario_id):
    usuario = get_object_or_404(Usuario, pk=usuario_id)
    if usuario.pk == request.session.get('usuario_id'):
        messages.error(request, 'No puedes eliminar la cuenta con la que tienes abierta esta sesión.')
        return redirect('admin_usuarios')
    return _eliminar_en_seccion(request, Usuario, usuario_id, 'admin_usuarios', 'la cuenta de usuario')


@requiere_rol('ADMIN_GERENTE')
def huespedes(request):
    busqueda = request.GET.get('q', '').strip()
    consulta = Huesped.objects.annotate(total_reservas=Count('reservas')).order_by('apellidos', 'nombres')
    if busqueda:
        consulta = consulta.filter(
            Q(nombres__icontains=busqueda) | Q(apellidos__icontains=busqueda) |
            Q(numero_documento__icontains=busqueda) | Q(correo__icontains=busqueda) |
            Q(telefono__icontains=busqueda)
        )
    return render(request, 'administracion/huespedes.html', _admin_contexto(
        request, 'guests', 'Directorio de huéspedes', 'CLIENTES DEL HOTEL',
        'Consulta perfiles, datos de contacto e historial de estancias.',
        huespedes=consulta, busqueda=busqueda, total_huespedes=Huesped.objects.count(),
    ))


@requiere_rol('ADMIN_GERENTE')
def formulario_huesped(request, huesped_id=None):
    instancia = get_object_or_404(Huesped, pk=huesped_id) if huesped_id else None
    formulario_clase = _form_admin(Huesped)
    if request.method == 'POST':
        formulario = formulario_clase(request.POST, instance=instancia)
        if formulario.is_valid():
            huesped = formulario.save()
            messages.success(request, f'El perfil de {huesped.nombres} quedó guardado.')
            return redirect('admin_huespedes')
    else:
        formulario = formulario_clase(instance=instancia)
    return render(request, 'administracion/formulario_huesped.html', _admin_contexto(
        request, 'guests', 'Editar huésped' if instancia else 'Registrar huésped',
        'PERFILES E HISTORIAL', 'Administra la información de contacto e identificación.',
        formulario=formulario, objeto=instancia,
    ))


@requiere_rol('ADMIN_GERENTE')
def detalle_huesped(request, huesped_id):
    huesped = get_object_or_404(Huesped, pk=huesped_id)
    historial = Reserva.objects.filter(huesped=huesped).select_related('habitacion').order_by('-fecha_entrada', '-id')
    return render(request, 'administracion/detalle_huesped.html', _admin_contexto(
        request, 'guests', f'{huesped.nombres} {huesped.apellidos}',
        'PERFIL E HISTORIAL', 'Información de contacto, identificación y estancias relacionadas.',
        huesped=huesped, historial=historial, total_reservas=historial.count(),
    ))


@requiere_rol('ADMIN_GERENTE')
def catalogo(request):
    tipos = TipoHabitacion.objects.annotate(total_habitaciones=Count('habitaciones')).order_by('nombre')
    servicios = Servicio.objects.order_by('categoria', 'nombre')
    return render(request, 'administracion/catalogo.html', _admin_contexto(
        request, 'catalog', 'Tipos y servicios', 'CATÁLOGO DEL HOTEL',
        'Configura capacidades, tarifas y servicios disponibles para las estancias.',
        tipos=tipos, servicios=servicios,
    ))


@requiere_rol('ADMIN_GERENTE')
def formulario_catalogo(request, clase, objeto_id=None):
    opciones = {'tipo': (TipoHabitacion, 'Tipo de habitación'), 'servicio': (Servicio, 'Servicio')}
    modelo, etiqueta = opciones[clase]
    instancia = get_object_or_404(modelo, pk=objeto_id) if objeto_id else None
    formulario_clase = _form_admin(modelo)
    if request.method == 'POST':
        formulario = formulario_clase(request.POST, instance=instancia)
        if formulario.is_valid():
            objeto = formulario.save()
            messages.success(request, f'{etiqueta} «{objeto}» quedó guardado.')
            return redirect('admin_catalogo')
    else:
        formulario = formulario_clase(instance=instancia)
    return render(request, 'administracion/formulario_catalogo.html', _admin_contexto(
        request, 'catalog', 'Editar ' + etiqueta.lower() if instancia else 'Añadir ' + etiqueta.lower(),
        'CATÁLOGO DEL HOTEL', 'Mantén el catálogo que utiliza la operación y el sitio público.',
        formulario=formulario, clase=clase, objeto=instancia, etiqueta=etiqueta,
    ))


@requiere_rol('ADMIN_GERENTE')
def finanzas(request):
    fecha_inicio = parse_date(request.GET.get('desde', ''))
    fecha_fin = parse_date(request.GET.get('hasta', ''))
    if fecha_inicio and fecha_fin and fecha_fin < fecha_inicio:
        fecha_inicio, fecha_fin = fecha_fin, fecha_inicio
    pagos = Pago.objects.select_related('reserva', 'reserva__huesped').order_by('-fecha_pago')
    facturas = Factura.objects.select_related('reserva').order_by('-fecha_emision')
    if fecha_inicio:
        pagos = pagos.filter(fecha_pago__date__gte=fecha_inicio)
        facturas = facturas.filter(fecha_emision__date__gte=fecha_inicio)
    if fecha_fin:
        pagos = pagos.filter(fecha_pago__date__lte=fecha_fin)
        facturas = facturas.filter(fecha_emision__date__lte=fecha_fin)
    suma_pagos = pagos.aggregate(total=Sum('monto'))['total'] or Decimal('0.00')
    saldo_total = facturas.aggregate(total=Sum('saldo_final'))['total'] or Decimal('0.00')
    return render(request, 'administracion/finanzas.html', _admin_contexto(
        request, 'finance', 'Pagos y facturas', 'CONTROL FINANCIERO',
        'Revisa los pagos registrados, saldos y documentos de estancia.',
        pagos=pagos, facturas=facturas,
        fecha_inicio=fecha_inicio.isoformat() if fecha_inicio else '',
        fecha_fin=fecha_fin.isoformat() if fecha_fin else '',
        suma_pagos=suma_pagos, saldo_total=saldo_total,
        total_pagos=Pago.objects.count(), total_facturas=Factura.objects.count(),
    ))


@requiere_rol('ADMIN_GERENTE')
def formulario_pago(request, pago_id=None):
    instancia = get_object_or_404(Pago, pk=pago_id) if pago_id else None
    formulario_clase = _form_admin(Pago, exclude=('fecha_pago',))
    if request.method == 'POST':
        formulario = formulario_clase(request.POST, instance=instancia)
        if formulario.is_valid():
            with transaction.atomic():
                pago = formulario.save()
                _sincronizar_pagos_factura(pago.reserva)
            messages.success(request, f'El pago #{pago.pk} quedó guardado.')
            return redirect('admin_finanzas')
    else:
        formulario = formulario_clase(instance=instancia)
    return render(request, 'administracion/formulario_pago.html', _admin_contexto(
        request, 'finance', 'Editar pago' if instancia else 'Registrar pago',
        'PAGOS Y FACTURAS', 'Registra el valor, la reserva asociada y el medio de pago.',
        formulario=formulario, objeto=instancia,
    ))


@requiere_rol('ADMIN_GERENTE')
def reportes(request):
    hoy = timezone.localdate()
    desde = parse_date(request.GET.get('desde', '')) or hoy.replace(day=1)
    hasta = parse_date(request.GET.get('hasta', '')) or hoy
    if hasta < desde:
        desde, hasta = hasta, desde
    desde_txt, hasta_txt = desde.isoformat(), hasta.isoformat()
    pagos = Pago.objects.filter(fecha_pago__date__range=(desde, hasta))
    reservas_periodo = Reserva.objects.filter(fecha_entrada__range=(desde, hasta))
    ingreso = pagos.aggregate(total=Sum('monto'))['total'] or Decimal('0.00')
    por_estado = list(reservas_periodo.values('estado').annotate(total=Count('id')).order_by('estado'))
    top_habitaciones = list(
        reservas_periodo.values('habitacion__numero', 'habitacion__piso')
        .annotate(total=Count('id')).order_by('-total')[:8]
    )
    ocupacion_total = Habitacion.objects.count()
    ocupadas = Habitacion.objects.filter(estado='OCUPADA').count()
    if request.GET.get('formato') == 'csv':
        respuesta = HttpResponse(content_type='text/csv; charset=utf-8')
        respuesta['Content-Disposition'] = 'attachment; filename="reporte-hotel.csv"'
        respuesta.write('\ufeff')
        escritor = csv.writer(respuesta)
        escritor.writerow(['Hotel Walena - Reporte administrativo', 'Desde', desde_txt, 'Hasta', hasta_txt])
        escritor.writerow(['Ingresos por pagos', str(ingreso)])
        escritor.writerow([])
        escritor.writerow(['Reservas por estado', 'Cantidad'])
        escritor.writerows([[item['estado'], item['total']] for item in por_estado])
        escritor.writerow([])
        escritor.writerow(['Habitación', 'Piso', 'Reservas'])
        escritor.writerows([[item['habitacion__numero'], item['habitacion__piso'], item['total']] for item in top_habitaciones])
        return respuesta
    return render(request, 'administracion/reportes.html', _admin_contexto(
        request, 'reports', 'Reportes del hotel', 'ANÁLISIS Y SEGUIMIENTO',
        'Consulta actividad e ingresos por periodo y exporta los datos para revisión.',
        desde=desde_txt, hasta=hasta_txt, ingreso=ingreso, por_estado=por_estado,
        top_habitaciones=top_habitaciones, total_reservas=reservas_periodo.count(),
        ocupacion_total=ocupacion_total, ocupadas=ocupadas,
        ocupacion_porcentaje=round(ocupadas * 100 / ocupacion_total) if ocupacion_total else 0,
        export_url=f'?desde={desde_txt}&hasta={hasta_txt}&formato=csv',
    ))


def _columnas_modelo(modelo):
    return [
        campo for campo in modelo._meta.concrete_fields
        if campo.name not in {'contrasena', 'version_sesion'}
        and not campo.primary_key
    ]


@requiere_rol('ADMIN_GERENTE')
def control_datos(request, modelo_key=None):
    items_modelo = [
        {'key': clave, 'label': etiqueta, 'count': modelo.objects.count()}
        for clave, (modelo, etiqueta) in MODELOS_ADMIN.items()
    ]
    modelo = None
    etiqueta = ''
    columnas = []
    filas = []
    busqueda = request.GET.get('q', '').strip()
    if modelo_key:
        if modelo_key not in MODELOS_ADMIN:
            messages.error(request, 'La tabla solicitada no está disponible en el control de datos.')
            return redirect('admin_control_datos')
        modelo, etiqueta = MODELOS_ADMIN[modelo_key]
        columnas = _columnas_modelo(modelo)
        consulta = modelo.objects.all().order_by('-pk')
        campos_texto = [
            campo.name for campo in columnas
            if getattr(campo, 'get_internal_type', lambda: '')() in ('CharField', 'TextField', 'EmailField')
        ]
        if busqueda:
            filtros = Q()
            for nombre_campo in campos_texto:
                filtros |= Q(**{f'{nombre_campo}__icontains': busqueda})
            if busqueda.isdigit():
                filtros |= Q(pk=int(busqueda))
            if campos_texto or busqueda.isdigit():
                consulta = consulta.filter(filtros)
        for objeto in consulta:
            celdas = []
            for campo in columnas:
                if campo.choices:
                    valor = getattr(objeto, f'get_{campo.name}_display')()
                else:
                    valor = getattr(objeto, campo.name)
                celdas.append(str(valor) if valor is not None else '—')
            filas.append({'pk': objeto.pk, 'celdas': celdas})
    return render(request, 'administracion/control_datos.html', _admin_contexto(
        request, 'data', 'Control de datos', 'ADMINISTRACIÓN DE REGISTROS',
        'Acceso administrativo a los modelos propios del hotel con formularios validados.',
        modelos=items_modelo, modelo_key=modelo_key, etiqueta=etiqueta,
        columnas=columnas, filas=filas, busqueda=busqueda,
    ))


@requiere_rol('ADMIN_GERENTE')
def control_datos_formulario(request, modelo_key, objeto_id=None):
    if modelo_key not in MODELOS_ADMIN:
        messages.error(request, 'La tabla solicitada no está disponible.')
        return redirect('admin_control_datos')
    modelo, etiqueta = MODELOS_ADMIN[modelo_key]
    instancia = get_object_or_404(modelo, pk=objeto_id) if objeto_id else None
    if modelo is Usuario:
        formulario_clase = AdminUsuarioForm
    else:
        excluidos = ('fecha_creacion', 'fecha_emision')
        formulario_clase = _form_admin(modelo, exclude=excluidos)
    if request.method == 'POST':
        formulario = formulario_clase(request.POST, instance=instancia)
        if formulario.is_valid():
            try:
                with transaction.atomic():
                    estado_anterior = instancia.estado if modelo is Reserva and instancia else None
                    habitacion_anterior = instancia.habitacion if modelo is Reserva and instancia else None
                    objeto = formulario.save()
                    if modelo is Pago:
                        _sincronizar_pagos_factura(objeto.reserva)
                    elif modelo is Reserva:
                        if objeto.estado == 'CHECKIN':
                            objeto.habitacion.estado = 'OCUPADA'
                            objeto.habitacion.save(update_fields=['estado', 'codigo_color'])
                        elif estado_anterior == 'CHECKIN' and habitacion_anterior:
                            habitacion_anterior.estado = 'EN_ASEO'
                            habitacion_anterior.save(update_fields=['estado', 'codigo_color'])
            except (IntegrityError, ValueError) as error:
                logger.exception('No se pudo guardar un registro desde Control de datos: %s', modelo_key)
                formulario.add_error(None, 'No se pudo guardar. Revisa los datos y las relaciones asociadas.')
            else:
                logger.info('Admin %s guardó %s pk=%s', request.session.get('usuario_id'), modelo_key, objeto.pk)
                messages.success(request, f'Registro de {etiqueta.lower()} guardado.')
                return redirect('admin_control_datos_modelo', modelo_key=modelo_key)
    else:
        formulario = formulario_clase(instance=instancia)
    return render(request, 'administracion/control_datos_formulario.html', _admin_contexto(
        request, 'data', 'Editar registro' if instancia else 'Añadir registro',
        etiqueta.upper(), 'Edita datos del modelo del hotel mediante campos validados.',
        formulario=formulario, modelo_key=modelo_key, etiqueta=etiqueta,
        objeto=instancia,
    ))


@requiere_rol('ADMIN_GERENTE')
def control_datos_eliminar(request, modelo_key, objeto_id):
    if modelo_key not in MODELOS_ADMIN:
        messages.error(request, 'La tabla solicitada no está disponible.')
        return redirect('admin_control_datos')
    modelo, etiqueta = MODELOS_ADMIN[modelo_key]
    objeto = get_object_or_404(modelo, pk=objeto_id)
    if request.method == 'POST':
        if modelo is Usuario and objeto.pk == request.session.get('usuario_id'):
            messages.error(request, 'No puedes eliminar la cuenta con la que tienes abierta esta sesión.')
            return redirect('admin_control_datos_modelo', modelo_key=modelo_key)
        try:
            with transaction.atomic():
                etiqueta_objeto = str(objeto)
                reserva_afectada = objeto.reserva if modelo is Pago else None
                if modelo is Reserva and objeto.estado == 'CHECKIN':
                    objeto.habitacion.estado = 'EN_ASEO'
                    objeto.habitacion.save(update_fields=['estado', 'codigo_color'])
                objeto.delete()
                if reserva_afectada:
                    _sincronizar_pagos_factura(reserva_afectada)
        except Exception as error:
            from django.db.models.deletion import ProtectedError
            if isinstance(error, ProtectedError):
                messages.error(request, 'Este registro tiene información relacionada protegida. Primero revisa esas relaciones en Control de datos.')
                return redirect('admin_control_datos_modelo', modelo_key=modelo_key)
            raise
        logger.warning('Admin %s eliminó %s pk=%s (%s)', request.session.get('usuario_id'), modelo_key, objeto_id, etiqueta_objeto)
        messages.success(request, f'Registro «{etiqueta_objeto}» eliminado.')
        return redirect('admin_control_datos_modelo', modelo_key=modelo_key)
    return render(request, 'administracion/confirmar_eliminacion.html', _admin_contexto(
        request, 'data', 'Confirmar eliminación', 'CONTROL DE DATOS',
        'Verifica el registro seleccionado antes de eliminarlo.',
        objeto=objeto, etiqueta=etiqueta, regreso=redirect('admin_control_datos_modelo', modelo_key=modelo_key).url,
    ))


@requiere_rol('ADMIN_GERENTE')
def eliminar_habitacion(request, habitacion_id):
    return _eliminar_en_seccion(request, Habitacion, habitacion_id, 'admin_habitaciones', 'la habitación')


@requiere_rol('ADMIN_GERENTE')
def eliminar_huesped(request, huesped_id):
    return _eliminar_en_seccion(request, Huesped, huesped_id, 'admin_huespedes', 'el huésped')


@requiere_rol('ADMIN_GERENTE')
def eliminar_reserva(request, reserva_id):
    reserva = get_object_or_404(Reserva, pk=reserva_id)
    if reserva.estado in ('CHECKIN', 'CHECKOUT'):
        messages.error(request, 'No se elimina una estancia en curso o cerrada desde aquí. Conserva el historial y gestiona sus relaciones en Control de datos.')
        return redirect('admin_reservas')
    return _eliminar_en_seccion(request, Reserva, reserva_id, 'admin_reservas', 'la reserva')


@require_POST
@requiere_rol('ADMIN_GERENTE')
def cambiar_estado_reserva(request, reserva_id, accion):
    reserva = get_object_or_404(Reserva.objects.select_related('habitacion__tipo'), pk=reserva_id)
    if accion == 'confirmar' and reserva.estado == 'PENDIENTE':
        if reserva.habitacion.estado in ('EN_ASEO', 'MANTENIMIENTO') or not _habitacion_admite_fechas(
            reserva.habitacion, reserva.fecha_entrada, reserva.fecha_salida, excluir_reserva_id=reserva.pk,
        ):
            messages.error(request, 'No se puede confirmar: la habitación no está habilitada o tiene otra reserva en esas fechas.')
        else:
            reserva.estado = 'CONFIRMADA'
            reserva.save(update_fields=['estado'])
            messages.success(request, f'La reserva #{reserva.pk} quedó confirmada.')
    elif accion == 'cancelar' and reserva.estado in ('PENDIENTE', 'CONFIRMADA'):
        reserva.estado = 'CANCELADA'
        reserva.save(update_fields=['estado'])
        messages.success(request, f'La reserva #{reserva.pk} quedó cancelada.')
    else:
        messages.error(request, 'La acción solicitada no es válida para el estado actual de la reserva.')
    return redirect('admin_reservas')


@requiere_rol('ADMIN_GERENTE')
def eliminar_catalogo(request, clase, objeto_id):
    mapa = {'tipo': TipoHabitacion, 'servicio': Servicio}
    if clase not in mapa:
        messages.error(request, 'Elemento de catálogo no disponible.')
        return redirect('admin_catalogo')
    modelo = mapa[clase]
    return _eliminar_en_seccion(request, modelo, objeto_id, 'admin_catalogo', 'el elemento del catálogo')


@requiere_rol('ADMIN_GERENTE')
def eliminar_pago(request, pago_id):
    pago = get_object_or_404(Pago, pk=pago_id)
    if request.method == 'POST':
        reserva = pago.reserva
        pago.delete()
        _sincronizar_pagos_factura(reserva)
        messages.success(request, 'El pago y su resumen financiero quedaron actualizados.')
        return redirect('admin_finanzas')
    return render(request, 'administracion/confirmar_eliminacion.html', {
        **_admin_contexto(request, 'finance', 'Confirmar eliminación', 'PAGOS Y FACTURAS',
                          'Comprueba la reserva asociada antes de eliminar el pago.'),
        'objeto': pago, 'etiqueta': 'el pago', 'regreso': reverse('admin_finanzas'),
    })


def _eliminar_en_seccion(request, modelo, objeto_id, destino, etiqueta):
    from django.db.models.deletion import ProtectedError
    objeto = get_object_or_404(modelo, pk=objeto_id)
    if request.method == 'POST':
        try:
            objeto.delete()
        except ProtectedError:
            messages.error(request, 'No se puede eliminar porque hay registros relacionados. Administra esas relaciones primero en Control de datos.')
        else:
            logger.warning('Admin %s eliminó %s pk=%s', request.session.get('usuario_id'), modelo._meta.model_name, objeto_id)
            messages.success(request, f'Se eliminó {etiqueta}.')
        return redirect(destino)
    return render(request, 'administracion/confirmar_eliminacion.html', {
        **_admin_contexto(request, 'data', 'Confirmar eliminación', 'ADMINISTRACIÓN DEL HOTEL',
                          'Comprueba las relaciones antes de confirmar esta acción.'),
        'objeto': objeto, 'etiqueta': etiqueta, 'regreso': redirect(destino).url,
    })
