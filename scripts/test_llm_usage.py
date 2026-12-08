"""用量电表（providers/llm.py 的 _USAGE）测试。

为什么要有这组测试：7 天账单对账的前提是「每一次付费请求都被记到正确的任务名下」。
两个失效模式都**不报错**，只会让账单悄悄变少或归错类：

  ① 某个付费出口忘了埋点 → 该任务的费用凭空消失，账单永远对不平；
  ② 调用点忘了传 task → 全部记成默认的 'chat'，按任务拆账失去意义。

所以这里同时做两件事：运行时跑一遍 5 个真实出口（确认各记一笔、标签正确），
再加一条静态检查（确认 scripts/ 下每个 _post_chat 调用点都显式传了 task）。
"""

import ast
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from providers import llm
except ImportError:
    from scripts.providers import llm

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))

ENV_KEYS = ('MINIMAX_API_KEY', 'ARK_API_KEY', 'ARK_MODEL',
            'DEEPSEEK_API_KEY', 'DOUBAO_API_KEY', 'AI_CALLS_ENABLED')


class _FakeResp:
    """最小响应替身：只提供 _record_usage 与调用方真正会碰到的属性。"""

    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload
        self.text = ''

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class _FakeSession:
    def __init__(self, resp):
        self._resp = resp
        self.trust_env = True
        self.calls = []

    def post(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self._resp


def _ok_payload(content='[]', **usage):
    """OpenAI 兼容的 200 响应体；content='[]' 让 analyze_events_* 干净返回。"""
    body = {'prompt_tokens': 100, 'completion_tokens': 20, 'total_tokens': 120}
    body.update(usage)
    return {'choices': [{'message': {'content': content}}], 'usage': body}


class TestUsageMeter(unittest.TestCase):
    def setUp(self):
        self._old = {k: os.environ.get(k) for k in ENV_KEYS}
        os.environ['MINIMAX_API_KEY'] = 'mm-test'
        os.environ['ARK_API_KEY'] = 'ark-test'
        os.environ['ARK_MODEL'] = 'ep-test'
        os.environ['DEEPSEEK_API_KEY'] = 'ds-test'
        os.environ['DOUBAO_API_KEY'] = 'db-test'
        os.environ.pop('AI_CALLS_ENABLED', None)
        llm.reset_usage()

    def tearDown(self):
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        llm.reset_usage()

    # ── 运行时：5 个出口真的各记一笔 ────────────────────────────
    def test_five_paid_exits_all_record_with_own_task_label(self):
        item = {'title': 't', 'url': 'https://example.com/a', 'source': 's', 'region': 'cn'}
        resp = _FakeResp(200, _ok_payload())
        with mock.patch.object(llm.requests, 'Session', return_value=_FakeSession(resp)), \
                mock.patch.object(llm._LLM_SESSION, 'post', return_value=resp):
            llm.analyze_events_minimax([item])
            llm.analyze_events_ark([item])
            llm.analyze_events_deepseek([item])
            llm.analyze_events_doubao([item])
            llm._post_chat({'url': 'https://x', 'model': 'm-1', 'key': 'k', 'name': 'n'},
                           'hi', task='score')

        tasks = [r['task'] for r in llm.usage_records()]
        self.assertEqual(
            tasks,
            ['analysis-minimax', 'analysis', 'analysis', 'analysis', 'score'],
            '5 个付费出口必须各记一笔，且 task 标签不能串味',
        )

    def test_recorded_tokens_match_response_usage(self):
        resp = _FakeResp(200, _ok_payload(prompt_tokens=111, completion_tokens=22,
                                          total_tokens=133))
        with mock.patch.object(llm._LLM_SESSION, 'post', return_value=resp):
            llm._post_chat({'url': 'https://x', 'model': 'm-1', 'key': 'k', 'name': 'n'},
                           'hi', task='trend')
        rec = llm.usage_records()[0]
        self.assertEqual(rec['prompt_tokens'], 111)
        self.assertEqual(rec['completion_tokens'], 22)
        self.assertEqual(rec['total_tokens'], 133)
        self.assertTrue(rec['ok'])
        self.assertEqual(rec['model'], 'm-1')

    def test_cached_tokens_read_from_prompt_tokens_details(self):
        payload = _ok_payload()
        payload['usage']['prompt_tokens_details'] = {'cached_tokens': 64}
        with mock.patch.object(llm._LLM_SESSION, 'post',
                               return_value=_FakeResp(200, payload)):
            llm._post_chat({'url': 'https://x', 'model': 'm-1', 'key': 'k', 'name': 'n'},
                           'hi', task='score')
        self.assertEqual(llm.usage_records()[0]['cached_tokens'], 64)

    # ── 反事实：响应缺 usage / 不是 JSON / 非 200，都不能崩 ──────
    def test_response_without_usage_field_does_not_crash(self):
        resp = _FakeResp(200, {'choices': [{'message': {'content': '[]'}}]})
        with mock.patch.object(llm._LLM_SESSION, 'post', return_value=resp):
            llm._post_chat({'url': 'https://x', 'model': 'm-1', 'key': 'k', 'name': 'n'},
                           'hi', task='score')
        rec = llm.usage_records()[0]
        self.assertEqual(rec['total_tokens'], 0, '缺 usage 时应记 0，不能猜')
        self.assertTrue(rec['ok'])

    def test_unparseable_response_does_not_crash(self):
        resp = _FakeResp(200, ValueError('not json'))
        with mock.patch.object(llm._LLM_SESSION, 'post', return_value=resp):
            llm._post_chat({'url': 'https://x', 'model': 'm-1', 'key': 'k', 'name': 'n'},
                           'hi', task='score')
        rec = llm.usage_records()[0]
        self.assertEqual(rec['total_tokens'], 0)
        self.assertTrue(rec['ok'], '解析失败不代表请求失败，ok 仍按 HTTP 状态判断')

    def test_non_200_is_recorded_but_flagged_not_ok(self):
        resp = _FakeResp(429, {'error': 'rate limited'})
        with mock.patch.object(llm._LLM_SESSION, 'post', return_value=resp):
            llm._post_chat({'url': 'https://x', 'model': 'm-1', 'key': 'k', 'name': 'n'},
                           'hi', task='score')
        recs = llm.usage_records()
        self.assertEqual(len(recs), 1, '失败的尝试也要留痕，否则算不出失败率')
        self.assertFalse(recs[0]['ok'])

    # ── 汇总与重置 ────────────────────────────────────────────
    def test_reset_usage_clears_records(self):
        with mock.patch.object(llm._LLM_SESSION, 'post',
                               return_value=_FakeResp(200, _ok_payload())):
            llm._post_chat({'url': 'https://x', 'model': 'm-1', 'key': 'k', 'name': 'n'},
                           'hi', task='score')
        self.assertEqual(len(llm.usage_records()), 1)
        llm.reset_usage()
        self.assertEqual(llm.usage_records(), [])
        self.assertEqual(llm.usage_summary()['calls'], 0)

    def test_usage_summary_groups_by_task_and_model(self):
        resp = _FakeResp(200, _ok_payload())
        with mock.patch.object(llm._LLM_SESSION, 'post', return_value=resp):
            llm._post_chat({'url': 'https://x', 'model': 'm-1', 'key': 'k', 'name': 'n'},
                           'hi', task='score')
            llm._post_chat({'url': 'https://x', 'model': 'm-1', 'key': 'k', 'name': 'n'},
                           'hi', task='score')
            llm._post_chat({'url': 'https://x', 'model': 'm-2', 'key': 'k', 'name': 'n'},
                           'hi', task='trend')
        summary = llm.usage_summary()
        self.assertEqual(summary['calls'], 3)
        self.assertEqual(summary['total_tokens'], 360)
        self.assertEqual(summary['by_task']['score']['calls'], 2)
        self.assertEqual(summary['by_task']['score']['total_tokens'], 240)
        self.assertEqual(summary['by_task']['trend']['calls'], 1)
        self.assertEqual(summary['by_model']['m-1']['calls'], 2)
        self.assertEqual(summary['by_model']['m-2']['calls'], 1)

    def test_summary_on_empty_meter_is_all_zero_not_keyerror(self):
        summary = llm.usage_summary()
        self.assertEqual(summary['calls'], 0)
        self.assertEqual(summary['prompt_tokens'], 0)
        self.assertEqual(summary['cached_tokens'], 0)
        self.assertEqual(summary['by_task'], {})
        self.assertEqual(summary['by_model'], {})

    # ── 静态检查：新增调用点不许漏传 task ───────────────────────
    def test_every_post_chat_call_site_passes_explicit_task(self):
        """`_post_chat` 默认 task='chat'。漏传不会报错，只会让这笔费用
        归到 'chat' 名下、按任务拆账时找不到主人——所以用 AST 卡死。"""
        offenders = []
        for root, _dirs, files in os.walk(SCRIPTS_DIR):
            for name in files:
                if not name.endswith('.py') or name.startswith('test_'):
                    continue
                path = os.path.join(root, name)
                if os.path.abspath(path) == os.path.abspath(llm.__file__):
                    continue  # 定义处自己不算
                with open(path, encoding='utf-8') as fh:
                    tree = ast.parse(fh.read(), filename=path)
                for node in ast.walk(tree):
                    if not isinstance(node, ast.Call):
                        continue
                    func = node.func
                    fname = getattr(func, 'attr', None) or getattr(func, 'id', None)
                    if fname != '_post_chat':
                        continue
                    if not any(kw.arg == 'task' for kw in node.keywords):
                        offenders.append(f'{os.path.relpath(path, SCRIPTS_DIR)}:{node.lineno}')
        self.assertEqual(offenders, [],
                         '这些 _post_chat 调用点没传 task，费用会记到默认的 chat 名下：'
                         + ', '.join(offenders))


if __name__ == '__main__':
    unittest.main(verbosity=2)
