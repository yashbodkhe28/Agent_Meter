def make_post(title, tags=[]):
    return {"title": title, "tags": tags}


def add_tag(post, tag):
    if tag not in post["tags"]:
        post["tags"].append(tag)
    return post
