from source_py1337x import Py1337xSource


def test_search():
    print("\n========== TEST SEARCH ==========")

    source = Py1337xSource()

    print("[TEST] Searching for Harry Potter in MOVIES...")

    results = source.search("Harry Potter", kind="movies")

    print(f"\n[RESULT] Number of results: {len(results)}")

    for i, result in enumerate(results, 1):
        print(f"\nTorrent {i}:")
        for key, value in result.items():
            print(f"  {key}: {value}")

    print("\n========== TEST COMPLETED ==========")


if __name__ == "__main__":
    test_search()