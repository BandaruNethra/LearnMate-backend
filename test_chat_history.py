"""Exercise chat persistence using a temporary database and a deterministic tutor."""
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import auth
import database
import main
import models


class ChatHistoryTest(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", poolclass=StaticPool,
                                    connect_args={"check_same_thread": False})
        models.Base.metadata.create_all(self.engine)
        sessions = sessionmaker(bind=self.engine)

        def get_db():
            with sessions() as db:
                yield db

        main.app.dependency_overrides[database.get_db] = get_db
        self.addCleanup(main.app.dependency_overrides.pop, database.get_db)
        self.addCleanup(self.engine.dispose)
        with sessions.begin() as db:
            db.add_all([models.User(id=i, email=f"student{i}@example.com") for i in (1, 2)])
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)

    def headers(self, user_id):
        token = auth.create_access_token({"id": user_id, "sub": f"student{user_id}@example.com"})
        return {"Authorization": f"Bearer {token}"}

    @patch("main.generate_learning_response", return_value="Tutor reply")
    def test_exchange_survives_reload_and_is_private(self, tutor):
        payload = {"user_id": 1, "message": "What is a loop?"}
        self.assertEqual(self.client.post("/chat", json=payload, headers=self.headers(1)).status_code, 200)
        self.assertEqual(self.client.get("/chat/history", headers=self.headers(1)).json(), [
            {"role": "user", "content": "What is a loop?"}, {"role": "assistant", "content": "Tutor reply"}])
        self.assertEqual(self.client.get("/chat/history", headers=self.headers(2)).json(), [])
        self.assertEqual(self.client.post("/chat", json=payload, headers=self.headers(2)).status_code, 403)
        self.assertEqual(self.client.get("/chat/history").status_code, 401)

    @patch("main.generate_learning_response", return_value="AI Error: unavailable")
    def test_failed_turn_is_not_saved(self, tutor):
        response = self.client.post("/chat", headers=self.headers(1), json={"user_id": 1, "message": "Hello"})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.client.get("/chat/history", headers=self.headers(1)).json(), [])
