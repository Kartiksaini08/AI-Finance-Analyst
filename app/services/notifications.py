from app.extensions import db
from app.models.models import Notification


def create_notification(username, title, message, category="info"):
    if not username or not title or not message:
        return None

    notification = Notification(
        username=username,
        category=category,
        title=title,
        message=message,
    )
    db.session.add(notification)
    return notification


def unread_notification_count(username):
    if not username:
        return 0
    return Notification.query.filter_by(username=username, is_read=False).count()
