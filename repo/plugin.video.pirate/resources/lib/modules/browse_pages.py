"""Map the skin's single-row pages onto local lists and remote API pages."""


def capacity(content):
    return {'movies': 6, 'providers': 5}.get(content, 3)


def bounds(page, size, from_widget):
    # Only the widget reserves its last card for navigation.
    start = max(0, (page - 1) * size - int(from_widget))
    return start, page * size - int(from_widget)


def page_count(count, size, from_widget):
    return (count + size - 1 + int(from_widget and count > size)) // size


def local(items, page, content, from_widget):
    size = capacity(content)
    total = page_count(len(items), size, from_widget)
    if total <= 1:
        return (items if page == 1 else []), total
    start, end = bounds(page, size, from_widget)
    return items[start:end], total


def remote(fetch, page, content, from_widget, api_size=20):
    """Read just the API pages intersecting this row. Trakt may omit totals."""
    size = capacity(content)
    start, end = bounds(page, size, from_widget)
    first, offset = divmod(start, api_size)
    records, count = [], None
    for index in range(first, end // api_size + 1):
        response = fetch(index + 1)
        if isinstance(response, dict):
            chunk = response['results']
            pages = min(response['total_pages'], 500)
            if 'total_results' in response:
                count = min(response['total_results'], pages * api_size)
            elif index + 1 >= pages:
                count = index * api_size + len(chunk)
        else:
            chunk = response
            if len(chunk) < api_size:
                count = index * api_size + len(chunk)
        records.extend(chunk)
        if count is not None and min(count, end) <= (index + 1) * api_size:
            break
    if count is not None and count <= size and page == 1:
        end = size
    total = page_count(count, size, from_widget) if count is not None else None
    has_next = count > end if count is not None else len(records) > offset + end - start
    return records[offset:offset + end - start], total, has_next
