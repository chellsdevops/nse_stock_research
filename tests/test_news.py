from app.services.news import articles_from_yahoo


def test_yahoo_news_keeps_title_source_and_time():
    articles = articles_from_yahoo(
        [
            {
                "content": {
                    "title": "Reliance raises guidance",
                    "summary": "The company updated its outlook.",
                    "pubDate": "2026-12-16T10:30:00Z",
                    "provider": {"displayName": "Reuters"},
                    "canonicalUrl": {"url": "https://example.com/reliance"},
                }
            },
            {
                "content": {
                    "title": "Same link",
                    "canonicalUrl": {"url": "https://example.com/reliance"},
                }
            },
            {"content": {"title": "No link"}},
        ]
    )
    assert len(articles) == 1
    assert articles[0]["title"] == "Reliance raises guidance"
    assert articles[0]["publisher"] == "Reuters"
    assert articles[0]["url"] == "https://example.com/reliance"
    assert articles[0]["published_at"].year == 2026
    assert articles[0]["summary"].startswith("The company")
