"""Lets the conversations that the Chakmati starts look at the clock."""

from datetime import datetime


class AutoChatPoller:
    """Looks at the listed conversations for new messages of theirs every few seconds (WhatsApp's unread counter is not enough: reading zeroes it)."""

    def __init__(self, runner, interval: float = 8.0):
        self._runner = runner
        self.interval = interval

    async def poll_once(self) -> None:
        await self._runner.poll()


class AutoChatTicker:
    def __init__(self, runner, interval: float = 60.0, clock=lambda: datetime.now().astimezone()):
        self._runner = runner
        self.interval = interval
        self._clock = clock

    async def poll_once(self) -> None:
        await self._runner.tick(self._clock())
