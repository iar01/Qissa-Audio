def test_author_comes_from_the_artist_tags() -> None:
    from mutagen.id3 import ID3, TPE1, TPE2

    from app.analysis.metadata import tag_author

    tags = ID3()
    assert tag_author(tags) is None
    assert tag_author(None) is None

    tags.add(TPE2(encoding=3, text=["Album Artist"]))
    assert tag_author(tags) == "Album Artist"

    tags.add(TPE1(encoding=3, text=["  J. K.   Rowling / Stephen Fry "]))
    assert tag_author(tags) == "J. K. Rowling"

    tags.add(TPE1(encoding=3, text=["Unknown Artist"]))
    assert tag_author(tags) == "Album Artist"
