"""Entry point for Simple Photo & Video Resizer."""


def main():
    # Free and Pro are one program: it always opens. The licence key is
    # entered inside the app (Settings > Licence), never at the door.
    from app.gui.main import launch_main_window
    launch_main_window()


if __name__ == "__main__":
    main()
