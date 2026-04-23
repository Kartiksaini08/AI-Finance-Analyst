from app.extensions import db
from datetime import datetime

# ---------------------------------------------------------------------
# Task 2: Create your model here 
# ---------------------------------------------------------------------
class Holding(db.Model):
    __tablename__ = 'holdings'  # Name of the table in the database
    # Primary key to uniquely identify each holding record
    id = db.Column(db.Integer, primary_key=True)
    # User who owns this holding
    username = db.Column(db.String(80), nullable=True, index=True)
    # Stock ticker symbol (e.g., AAPL, TSLA)
    # Indexed for faster lookup inside each user's portfolio
    ticker = db.Column(db.String(16), nullable=False, index=True)
    # Quantity of shares owned by the user
    # Default is 0.0 to avoid null or missing entries
    quantity = db.Column(db.Float, nullable=False, default=0.0)
    average_cost = db.Column(db.Float, nullable=True)
    # Representation method for debugging and logging
    def __repr__(self):
        return f"<Holding {self.username}:{self.ticker} x {self.quantity}>"

    __table_args__ = (
        db.UniqueConstraint("username", "ticker", name="uq_holding_user_ticker"),
    )


class User(db.Model):
    __tablename__ = 'users'

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), nullable=False, unique=True, index=True)
    email = db.Column(db.String(255), nullable=True, index=True)
    email_alerts = db.Column(db.Boolean, nullable=False, default=True)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    def __repr__(self):
        return f"<User {self.username}>"


class WatchlistItem(db.Model):
    __tablename__ = 'watchlist_items'

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), nullable=False, index=True)
    ticker = db.Column(db.String(16), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        db.UniqueConstraint("username", "ticker", name="uq_watchlist_user_ticker"),
    )

    def __repr__(self):
        return f"<WatchlistItem {self.username}:{self.ticker}>"


class Transaction(db.Model):
    __tablename__ = 'transactions'

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), nullable=False, index=True)
    ticker = db.Column(db.String(16), nullable=False, index=True)
    side = db.Column(db.String(8), nullable=False)
    quantity = db.Column(db.Float, nullable=False)
    price = db.Column(db.Float, nullable=False)
    total = db.Column(db.Float, nullable=False)
    realized_pnl = db.Column(db.Float, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)

    def __repr__(self):
        return f"<Transaction {self.username}:{self.side} {self.ticker} x {self.quantity}>"


class PriceAlert(db.Model):
    __tablename__ = 'price_alerts'

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), nullable=False, index=True)
    ticker = db.Column(db.String(16), nullable=False, index=True)
    condition = db.Column(db.String(8), nullable=False)
    target_price = db.Column(db.Float, nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True, index=True)
    triggered_at = db.Column(db.DateTime, nullable=True)
    last_checked_price = db.Column(db.Float, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)

    def __repr__(self):
        return f"<PriceAlert {self.username}:{self.ticker} {self.condition} {self.target_price}>"


class MarketQuote(db.Model):
    __tablename__ = 'market_quotes'

    id = db.Column(db.Integer, primary_key=True)
    ticker = db.Column(db.String(16), nullable=False, unique=True, index=True)
    company = db.Column(db.String(255), nullable=True)
    price = db.Column(db.Float, nullable=True)
    change_pct = db.Column(db.Float, nullable=True)
    pe_ratio = db.Column(db.Float, nullable=True)
    beta = db.Column(db.Float, nullable=True)
    sector = db.Column(db.String(120), nullable=True)
    history_json = db.Column(db.Text, nullable=True)
    data_source = db.Column(db.String(80), nullable=True)
    last_refreshed_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)

    def __repr__(self):
        return f"<MarketQuote {self.ticker} @ {self.last_refreshed_at.isoformat()}>"


class AnalysisHistory(db.Model):
    __tablename__ = 'analysis_history'  # Table name in the database
    # Primary key for unique identification
    id = db.Column(db.Integer, primary_key=True)
    # User who generated this analysis
    username = db.Column(db.String(80), nullable=True, index=True)
    # Stock ticker symbol associated with this analysis
    ticker = db.Column(db.String(16), nullable=False, index=True)
    # The AI-generated analysis text stored as a large text field
    analysis = db.Column(db.Text, nullable=False)
    # Timestamp when this analysis was created
    # Automatically set to the current UTC time
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    # Representation method for debugging and logging
    def __repr__(self):
        return f"<AnalysisHistory {self.username}:{self.ticker} @ {self.created_at.isoformat()}>"


class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), nullable=False, index=True)
    category = db.Column(db.String(40), nullable=False, default="info", index=True)
    title = db.Column(db.String(160), nullable=False)
    message = db.Column(db.Text, nullable=False)
    is_read = db.Column(db.Boolean, nullable=False, default=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)

    def __repr__(self):
        return f"<Notification {self.username}:{self.category} read={self.is_read}>"
