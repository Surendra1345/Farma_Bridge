from sqlalchemy import func
from sqlalchemy.orm import Session
from model.user import User


class UserRepository:
    def __init__(self, db: Session):
        self.db = db
    def get_by_id(self, user_id: int) -> User | None:
        return self.db.query(User).filter(User.id == user_id).first()
    def get_by_email(self, email: str) -> User | None:
        return self.db.query(User).filter(func.lower(User.email) == email.strip().lower()).first()

    def get_by_phone(self, phone: str) -> User | None:
        return self.db.query(User).filter(User.phone_number == phone).first()

    def get_by_phone_or_email(self, phone_number: str, email: str) -> User | None:
        return (
            self.db.query(User)
            .filter((User.phone_number == phone_number) | (func.lower(User.email) == email.strip().lower()))
            .first()
        )

    def create(self, user: User) -> User:
        self.db.add(user)
        self.db.commit()
        self.db.refresh(user)
        return user

    def update(self, user: User) -> User:
        self.db.commit()
        self.db.refresh(user)
        return user