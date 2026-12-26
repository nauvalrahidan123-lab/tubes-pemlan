from abc import ABC, abstractmethod


class INotifier(ABC):
    @abstractmethod
    def notify(self, user_id: int, message: str) -> None:
        ...


class ConsoleNotifier(INotifier):
    def notify(self, user_id: int, message: str) -> None:
        print(f"[NOTIF user={user_id}] {message}")


class InMemoryNotifier(INotifier):
    def __init__(self):
        self.sent: list[tuple[int, str]] = []

    def notify(self, user_id: int, message: str) -> None:
        self.sent.append((user_id, message))


def send_notification(
    notifier: INotifier,
    user_id: int,
    message: str,
    target_url: str | None = None,
) -> None:
    """Kirim notifikasi dengan target_url opsional tanpa mematahkan fake/mock notifier 2-argumen."""
    if target_url is None:
        notifier.notify(user_id, message)
        return
    try:
        notifier.notify(user_id, message, target_url=target_url)  # type: ignore[call-arg]
    except TypeError:
        notifier.notify(user_id, message)


class DatabaseNotifier(INotifier):
    """Menyimpan notifikasi secara persisten ke tabel notifications (DIP)."""

    def __init__(self, repo, default_title: str = "Notifikasi", default_type: str = "general"):
        self.repo = repo
        self.default_title = default_title
        self.default_type = default_type

    def notify(self, user_id: int, message: str, target_url: str | None = None) -> None:
        from models import Notification

        self.repo.add(
            Notification(
                user_id=user_id,
                title=self.default_title,
                message=message,
                type=self.default_type,
                target_url=target_url,
                is_read=False,
            )
        )
        self.repo.commit()


class CompositeNotifier(INotifier):
    """Menjalankan beberapa INotifier sekaligus (mis. DB persisten + Socket.IO real-time)."""

    def __init__(self, notifiers: list[INotifier]):
        self.notifiers = notifiers

    def notify(self, user_id: int, message: str, target_url: str | None = None) -> None:
        for notifier in self.notifiers:
            send_notification(notifier, user_id, message, target_url=target_url)