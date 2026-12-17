from nicegui.testing import User, user_simulation

from open_label import app


async def test_main_page_layout():
    async with user_simulation(root=app.root) as user:
        user: User
        await user.open("/")
        await user.should_see(marker="app-title")
        await user.should_see(marker="canvas-area")
        await user.should_see("Properties")
        await user.should_see("Nothing selected.")
