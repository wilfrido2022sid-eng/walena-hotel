from django.urls import path
from . import views
from . import admin_views

urlpatterns = [
    path('admin/', views.panel_administracion, name='panel_administracion'),
    path('admin/hotel/', views.configuracion_hotel, name='configuracion_hotel'),
    path('admin/habitaciones/', admin_views.habitaciones, name='admin_habitaciones'),
    path('admin/habitaciones/nueva/', admin_views.formulario_habitacion, name='admin_habitacion_nueva'),
    path('admin/habitaciones/<int:habitacion_id>/editar/', admin_views.formulario_habitacion, name='admin_habitacion_editar'),
    path('admin/habitaciones/<int:habitacion_id>/eliminar/', admin_views.eliminar_habitacion, name='admin_habitacion_eliminar'),
    path('admin/usuarios/', admin_views.usuarios, name='admin_usuarios'),
    path('admin/usuarios/nuevo/', admin_views.formulario_usuario, name='admin_usuario_nuevo'),
    path('admin/usuarios/<int:usuario_id>/editar/', admin_views.formulario_usuario, name='admin_usuario_editar'),
    path('admin/usuarios/<int:usuario_id>/estado/', admin_views.cambiar_estado_usuario, name='admin_usuario_estado'),
    path('admin/usuarios/<int:usuario_id>/eliminar/', admin_views.eliminar_usuario, name='admin_usuario_eliminar'),
    path('admin/reservas/', admin_views.reservas, name='admin_reservas'),
    path('admin/reservas/nueva/', admin_views.formulario_reserva, name='admin_reserva_nueva'),
    path('admin/reservas/<int:reserva_id>/editar/', admin_views.formulario_reserva, name='admin_reserva_editar'),
    path('admin/reservas/<int:reserva_id>/eliminar/', admin_views.eliminar_reserva, name='admin_reserva_eliminar'),
    path('admin/reservas/<int:reserva_id>/checkin/', admin_views.checkin_reserva, name='admin_checkin_reserva'),
    path('admin/reservas/<int:reserva_id>/checkout/', admin_views.checkout_reserva, name='admin_checkout_reserva'),
    path('admin/reservas/<int:reserva_id>/<str:accion>/', admin_views.cambiar_estado_reserva, name='admin_reserva_cambiar_estado'),
    path('admin/huespedes/', admin_views.huespedes, name='admin_huespedes'),
    path('admin/huespedes/nuevo/', admin_views.formulario_huesped, name='admin_huesped_nuevo'),
    path('admin/huespedes/<int:huesped_id>/editar/', admin_views.formulario_huesped, name='admin_huesped_editar'),
    path('admin/huespedes/<int:huesped_id>/', admin_views.detalle_huesped, name='admin_huesped_detalle'),
    path('admin/huespedes/<int:huesped_id>/eliminar/', admin_views.eliminar_huesped, name='admin_huesped_eliminar'),
    path('admin/catalogo/', admin_views.catalogo, name='admin_catalogo'),
    path('admin/catalogo/<str:clase>/nuevo/', admin_views.formulario_catalogo, name='admin_catalogo_nuevo'),
    path('admin/catalogo/<str:clase>/<int:objeto_id>/editar/', admin_views.formulario_catalogo, name='admin_catalogo_editar'),
    path('admin/catalogo/<str:clase>/<int:objeto_id>/eliminar/', admin_views.eliminar_catalogo, name='admin_catalogo_eliminar'),
    path('admin/finanzas/', admin_views.finanzas, name='admin_finanzas'),
    path('admin/finanzas/pagos/nuevo/', admin_views.formulario_pago, name='admin_pago_nuevo'),
    path('admin/finanzas/pagos/<int:pago_id>/editar/', admin_views.formulario_pago, name='admin_pago_editar'),
    path('admin/finanzas/pagos/<int:pago_id>/eliminar/', admin_views.eliminar_pago, name='admin_pago_eliminar'),
    path('admin/reportes/', admin_views.reportes, name='admin_reportes'),
    path('admin/datos/', admin_views.control_datos, name='admin_control_datos'),
    path('admin/datos/<str:modelo_key>/', admin_views.control_datos, name='admin_control_datos_modelo'),
    path('admin/datos/<str:modelo_key>/nuevo/', admin_views.control_datos_formulario, name='admin_control_datos_nuevo'),
    path('admin/datos/<str:modelo_key>/<int:objeto_id>/editar/', admin_views.control_datos_formulario, name='admin_control_datos_editar'),
    path('admin/datos/<str:modelo_key>/<int:objeto_id>/eliminar/', admin_views.control_datos_eliminar, name='admin_control_datos_eliminar'),
    
    # ==========================================
    # 1. RUTA RAÍZ (Vista Principal del Cliente)
    # ==========================================
    path('', views.landing_page, name='landing_page'),
    path('habitaciones/', views.vista_habitaciones, name='habitaciones'),
    path('disponibilidad/', views.consulta_disponibilidad, name='disponibilidad'),
    path('servicios/', views.servicios_publicos, name='servicios_publicos'),
    path('zona/', views.zona_publica, name='zona_publica'),
    path('galeria/', views.galeria_publica, name='galeria_publica'),
    path('contacto/', views.contacto_publico, name='contacto_publico'),

    # Portal del huésped (separado del acceso interno de recepción)
    path('mi-cuenta/', views.portal_huesped, name='portal_huesped'),
    path('mi-cuenta/iniciar-sesion/', views.login_huesped, name='login_huesped'),
    path('mi-cuenta/crear-cuenta/', views.registro_huesped, name='registro_huesped'),
    path('mi-cuenta/verificar-codigo/', views.verificar_registro_huesped, name='verificar_registro_huesped'),
    path('mi-cuenta/definir-contrasena/', views.definir_contrasena_huesped, name='definir_contrasena_huesped'),
    path('mi-cuenta/cerrar-sesion/', views.cerrar_sesion_huesped, name='cerrar_sesion_huesped'),
    path('mi-cuenta/recuperar-contrasena/', views.recuperar_clave, name='recuperar_clave_huesped'),

    # ==========================================
    # 2. ACCESO Y SEGURIDAD (Login del Personal)
    # ==========================================
    path('login/', views.iniciar_sesion, name='login'),
    path('logout/', views.cerrar_sesion, name='logout'),
    path('cambiar-clave/', views.cambiar_clave, name='cambiar_clave'),

    # Rutas para recuperación de contraseña (OTP)
    path('recuperar-clave/', views.recuperar_clave, name='recuperar_clave'),
    path('verificar-codigo/', views.verificar_codigo, name='verificar_codigo'),
    path('restablecer-clave/', views.restablecer_clave, name='restablecer_clave'),

    # ==========================================
    # 3. PANEL ADMINISTRATIVO (SysHSENA - Recepción/Gerencia)
    # ==========================================
    path('panel/', views.inicio, name='inicio'),

    path('reserva/crear/<int:habitacion_id>/', views.crear_reserva, name='crear_reserva'),
    
    # Operaciones y Procesos
    path('reservas/', views.listar_reservas, name='listar_reservas'),
    path('reservas/<int:reserva_id>/editar/', views.editar_reserva, name='editar_reserva'),
    path('reservas/<int:reserva_id>/cancelar/', views.cancelar_reserva, name='cancelar_reserva'),
    path('checkin/<int:reserva_id>/', views.registrar_checkin, name='checkin'),
    path('checkout/<int:reserva_id>/', views.registrar_checkout, name='checkout'),
    path('facturas/<int:factura_id>/', views.ver_factura_estancia, name='factura_estancia'),
    path('habitacion/liberar/<int:habitacion_id>/', views.cambiar_estado_habitacion, name='liberar_habitacion'),

    # Módulo CRUD Huéspedes
    path('huespedes/', views.listar_huespedes, name='listar_huespedes'),
    path('huesped/crear/', views.crear_huesped, name='crear_huesped'),
    path('huesped/editar/<int:huesped_id>/', views.editar_huesped, name='editar_huesped'),
    path('huesped/detalle/<int:huesped_id>/', views.detalle_huesped, name='detalle_huesped'),
    path('reservas/<int:reserva_id>/agregar_servicio/', views.agregar_servicio_reserva, name='agregar_servicio_reserva'),

    # Módulo CRUD Usuarios
    path('usuarios/', views.listar_usuarios, name='listar_usuarios'),
    path('usuarios/crear/', views.crear_usuario, name='crear_usuario'),
    path('usuarios/editar/<int:usuario_id>/', views.editar_usuario, name='editar_usuario'),
    path('usuarios/estado/<int:usuario_id>/', views.cambiar_estado_usuario, name='cambiar_estado_usuario'),
]


