# -*- coding: utf-8 -*-
"""#3718 候选池只读端点：信封与空态语义（请求时绝不直连 fundfof）。"""


class TestEndpoint:
    def test_get_blackhorse_candidates_returns_envelope(self, client):
        resp = client.get('/api/market/blackhorse-candidates/')
        assert resp.status_code == 200
        body = resp.get_json()
        assert body['message'] == 'success'
        assert body['data']['candidates'] == []
        assert body['data']['empty_message'] == '暂无候选'
