from flask_sqlalchemy import SQLAlchemy
from flask_caching import Cache
from flask_jwt_extended import JWTManager
from flask_migrate import Migrate

db = SQLAlchemy()
cache = Cache(config={"CACHE_TYPE": "SimpleCache"})
jwt = JWTManager()
migrate = Migrate()
