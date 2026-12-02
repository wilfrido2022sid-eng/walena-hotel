import os

from django.contrib.auth.hashers import make_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import transaction

from hotel_web.models import Usuario


class Command(BaseCommand):
    help = "Crea o actualiza una cuenta ADMIN_GERENTE usando variables temporales de entorno."

    def handle(self, *args, **options):
        nombre = os.environ.get("BOOTSTRAP_ADMIN_NOMBRE", "").strip()
        correo = os.environ.get("BOOTSTRAP_ADMIN_CORREO", "").strip().lower()
        clave = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")
        apellidos = os.environ.get("BOOTSTRAP_ADMIN_APELLIDOS", "Administrador").strip()

        if not any((nombre, correo, clave)):
            self.stdout.write("Bootstrap de administrador omitido: no se configuraron variables.")
            return

        if not all((nombre, correo, clave)):
            raise CommandError(
                "Configura BOOTSTRAP_ADMIN_NOMBRE, BOOTSTRAP_ADMIN_CORREO y "
                "BOOTSTRAP_ADMIN_PASSWORD para crear la cuenta."
            )

        if len(nombre) > 80:
            raise CommandError("El nombre de administrador no puede superar 80 caracteres.")
        if len(apellidos) > 80:
            raise CommandError("Los apellidos de administrador no pueden superar 80 caracteres.")
        try:
            validate_email(correo)
        except ValidationError as exc:
            raise CommandError("El correo de administrador no tiene un formato válido.") from exc
        if len(clave) < 6 or len(clave) > 128:
            raise CommandError("La contraseña debe tener entre 6 y 128 caracteres.")

        with transaction.atomic():
            por_correo = Usuario.objects.select_for_update().filter(correo__iexact=correo).first()
            por_nombre = Usuario.objects.select_for_update().filter(nombres__iexact=nombre).first()

            if por_correo and por_nombre and por_correo.pk != por_nombre.pk:
                raise CommandError(
                    "El correo y el nombre ya pertenecen a cuentas distintas; no se modificó ninguna."
                )

            usuario = por_correo or por_nombre
            if usuario and usuario.huesped_id:
                raise CommandError(
                    "La cuenta encontrada está vinculada a un huésped; no se modificó."
                )
            creado = usuario is None
            if creado:
                usuario = Usuario(nombres=nombre, apellidos=apellidos)

            usuario.nombres = nombre
            usuario.correo = correo
            usuario.contrasena = make_password(clave)
            usuario.rol = "ADMIN_GERENTE"
            usuario.activo = True
            if not usuario.apellidos:
                usuario.apellidos = apellidos
            if not creado:
                usuario.version_sesion += 1
            usuario.save()

        accion = "creada" if creado else "actualizada"
        self.stdout.write(self.style.SUCCESS(f"Cuenta ADMIN_GERENTE {accion} correctamente."))
