"""PSX-OBJ Blender integration."""


def register():
    from . import ui

    ui.register()


def unregister():
    from . import ui

    ui.unregister()
