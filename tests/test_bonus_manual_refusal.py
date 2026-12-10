"""Ручная правка бонусов при повреждённом журнале клиента (решение владельца Р-13 п. 1).

После Р-12 ручная правка сначала дожигает истёкшее и читает журнал клиента. Если
строку журнала нельзя разобрать, бот раньше молчал: админ вводил цифру, ответа не
было, карточка не менялась. Теперь — понятный отказ, а в журнал работы — номер
клиента и строки (без телефона).

Второй тест сторожит форму кода: все четыре места ручной правки (`client_edit_apply` —
два поля, `/client_set_bonus`, `/client_add_bonus`) идут через одну обёртку, и ни одно
не зовёт `apply_manual_bonus` мимо неё — иначе отказ потеряется в одном из мест.
"""

import ast
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import bot
from loyalty.store import LedgerLoadError

BOT_PY = Path(__file__).resolve().parent.parent / "bot.py"
REFUSAL = "Журнал бонусов клиента повреждён, правка не сделана — напишите разработчику."


class ManualBonusRefusalTests(unittest.IsolatedAsyncioTestCase):
    async def test_broken_ledger_answers_refusal(self):
        msg = MagicMock()
        msg.answer = AsyncMock()
        msg.from_user.id = 42
        broken = AsyncMock(side_effect=LedgerLoadError(7, 3, "пометка не объект"))
        with patch.object(bot, "apply_manual_bonus", new=broken):
            done = await bot._manual_bonus_or_refuse(
                msg, MagicMock(), 3, new_balance=500, source="client_set_bonus")
        self.assertFalse(done)
        msg.answer.assert_awaited_once_with(REFUSAL)

    async def test_readable_ledger_applies_silently(self):
        msg = MagicMock()
        msg.answer = AsyncMock()
        msg.from_user.id = 42
        ok = AsyncMock(return_value=500)
        with patch.object(bot, "apply_manual_bonus", new=ok):
            done = await bot._manual_bonus_or_refuse(
                msg, "conn", 3, add=100, source="client_add_bonus")
        self.assertTrue(done)
        msg.answer.assert_not_awaited()
        args, kwargs = ok.await_args
        self.assertEqual(args, ("conn", 3))
        self.assertEqual(kwargs["add"], 100)
        self.assertEqual(kwargs["actor_id"], 42)
        self.assertEqual(kwargs["source"], "client_add_bonus")


def calls_in(function_name: str) -> list[str]:
    tree = ast.parse(BOT_PY.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            return [
                getattr(inner.func, "id", None) or getattr(inner.func, "attr", None)
                for inner in ast.walk(node)
                if isinstance(inner, ast.Call)
            ]
    raise AssertionError(f"функция {function_name} не найдена в bot.py")


class ManualBonusCallSitesTests(unittest.TestCase):
    def test_every_manual_edit_goes_through_refusal_wrapper(self):
        expected = {"client_edit_apply": 2, "client_set_bonus": 1, "client_add_bonus": 1}
        for handler, count in expected.items():
            calls = calls_in(handler)
            self.assertEqual(calls.count("_manual_bonus_or_refuse"), count, handler)
            self.assertNotIn("apply_manual_bonus", calls, handler)


if __name__ == "__main__":
    unittest.main()
