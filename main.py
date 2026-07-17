"""NcatBot application entry point."""

from ncatbot.app import BotClient


bot = BotClient()


if __name__ == "__main__":
    bot.run()
