import { test } from "node:test";
import assert from "node:assert/strict";
import { toLightweightThumbUrl } from "./thumbUrl.ts";

test("pbs.twimg.com/media/: name=large は name=small にする", () => {
  assert.equal(
    toLightweightThumbUrl("https://pbs.twimg.com/media/HXnb3c0bsAA6bu8.jpg?format=jpg&name=large"),
    "https://pbs.twimg.com/media/HXnb3c0bsAA6bu8.jpg?format=jpg&name=small",
  );
});

test("pbs.twimg.com/media/: name=orig は name=small にする", () => {
  assert.equal(
    toLightweightThumbUrl("https://pbs.twimg.com/media/HXnb3c0bsAA6bu8?format=png&name=orig"),
    "https://pbs.twimg.com/media/HXnb3c0bsAA6bu8?format=png&name=small",
  );
});

test("pbs.twimg.com/media/: 拡張子つきでクエリなしなら name=small を足す", () => {
  assert.equal(
    toLightweightThumbUrl("https://pbs.twimg.com/media/HTVeNPDbwAAnf8C.jpg"),
    "https://pbs.twimg.com/media/HTVeNPDbwAAnf8C.jpg?name=small",
  );
  assert.equal(
    toLightweightThumbUrl("https://pbs.twimg.com/media/HXnb3c0bsAA6bu8.png"),
    "https://pbs.twimg.com/media/HXnb3c0bsAA6bu8.png?name=small",
  );
});

test("pbs.twimg.com/media/: format だけで name がなければ name=small を足す", () => {
  assert.equal(
    toLightweightThumbUrl("https://pbs.twimg.com/media/HXnb3c0bsAA6bu8?format=jpg"),
    "https://pbs.twimg.com/media/HXnb3c0bsAA6bu8?format=jpg&name=small",
  );
});

test("pbs.twimg.com/media/: すでに name=small / name=thumb ならそのまま", () => {
  for (const u of [
    "https://pbs.twimg.com/media/HXnb3c0bsAA6bu8.jpg?name=small",
    "https://pbs.twimg.com/media/HXnb3c0bsAA6bu8?format=jpg&name=thumb",
  ]) {
    assert.equal(toLightweightThumbUrl(u), u);
  }
});

test("pbs.twimg.com の /media/ 以外（動画のサムネ・news_img・プロフィール画像）はそのまま", () => {
  for (const u of [
    "https://pbs.twimg.com/amplify_video_thumb/2116918599181012992/img/NyAERP7A4fxqeWsI.jpg",
    "https://pbs.twimg.com/ext_tw_video_thumb/2124605142368681984/pu/img/-w56xO5Dvjkh8j8s.jpg",
    "https://pbs.twimg.com/news_img/2107743919966679041/OBoUs4Mu?format=jpg&name=orig",
    "https://pbs.twimg.com/profile_images/1234/abc_400x400.jpg",
  ]) {
    assert.equal(toLightweightThumbUrl(u), u);
  }
});

test("X 以外の外部 URL（note・YouTube・Web）はそのまま", () => {
  for (const u of [
    "https://assets.st-note.com/production/uploads/images/326319745/rectangle_large_type_2_0b5d74ca0930f7a2f879f498f89158d8.png?fit=bounds&quality=85&width=1280",
    "https://i.ytimg.com/vi/WVFsWkBB0Fg/hqdefault.jpg",
    "https://prcdn.freetls.fastly.net/release_image/10591/1016/x-1200x630.png?format=jpeg&auto=webp&fit=bounds&width=2400&height=1260",
    "https://example.com/media/abc.jpg",
    "http://pbs.twimg.com/media/abc.jpg",
  ]) {
    assert.equal(toLightweightThumbUrl(u), u);
  }
});

test("手元の /thumb-fallback/... はそのまま", () => {
  for (const u of ["/thumb-fallback/0.jpg", "/thumb-fallback/5.jpg"]) {
    assert.equal(toLightweightThumbUrl(u), u);
  }
});

test("壊れた文字列でも例外を投げず、そのまま返す", () => {
  for (const u of ["", "https://", "https://pbs.twimg.com/media/", "https://pbs.twimg.com/media/%E0%A4%A", "not a url", "https://[bad"]) {
    assert.doesNotThrow(() => toLightweightThumbUrl(u));
    assert.equal(typeof toLightweightThumbUrl(u), "string");
  }
  assert.equal(toLightweightThumbUrl("not a url"), "not a url");
  assert.equal(toLightweightThumbUrl("https://[bad"), "https://[bad");
});
