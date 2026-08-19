# Xiaodaren Share-Code Roadmap

## Contents

1. Confirmed Android 1.2.7 flow
2. Response branches
3. Planned module boundary
4. Validation and cache record
5. Open questions

## 1. Confirmed Android 1.2.7 flow

The share-code dialog reaches `n0/j`. In the network branch it constructs a SOAP request with:

```text
operation: bookview
endpoint: http://api.maiya.com/MaiyaFunc.php/
namespace: urn:MaiyaFunc
SOAPAction: urn:MaiyaFunc#bookview
parameters:
  strpid: device product identifier
  sharecode: user-entered code
```

The returned string is treated as a content URL. The later installer still uses the same metadata, slot-selection, copy, and optional binding flow as other network imports.

This is evidence from the Xiaodaren/XDR QPen Android 1.2.7 APK. Treat endpoint availability and response shape as runtime state.

## 2. Response branches

The APK handles at least these branches:

1. A URL matching `http://HOST:PORT/book/share/NN`: append `.json`, fetch metadata, and retain the content URL as `path`.
2. A URL containing `getcodeurl.php?code=`: fetch the indirection response, trim it, and use the returned URL.
3. A direct URL: download it directly.
4. If the downloaded extension is `dab`, read up to the first 1024 bytes and parse package metadata.
5. For other extensions, synthesize metadata including `name`, `ext`, `guid`, `number`, `offset`, `category`, `cover`, `path`, and `size`.

After metadata exists, Android chooses `.dar` for category 0 and `.das` for nonzero category. The standalone tool should keep that mapping but run the verified binder independently of the 908d client profile gate.

## 3. Planned module boundary

Implement a future `scripts/share_code_install.py` as orchestration, not as another binder:

```text
read_product_identity(target) -> strpid
resolve_share_code(strpid, sharecode) -> raw_response, content_url
fetch_metadata(content_url) -> normalized manifest
download_source(manifest) -> temporary source, sha256
installation_profile(...) -> route, ext, slot, cover/content fields
install_package(...) -> existing transactional installer
verify_package(...) -> existing token and immutable-range verifier
```

Expose separate `resolve`, `download`, and `install` commands so network resolution can be recorded before writing a mounted device.

## 4. Validation and cache record

Persist a JSON record for every resolved code:

```json
{
  "schema": "xdr.share-code-cache.v1",
  "share_code": "SHARE_CODE",
  "strpid": "PRODUCT_ID",
  "resolved_at": "ISO-8601",
  "response_sha256": "SHA256",
  "content_url_origin": "scheme+host",
  "manifest": {},
  "source_sha256": "SHA256",
  "source_size": 0,
  "route": "direct|smart|ordinary",
  "slot": 0,
  "destination": "USER/CUSTOM/NNN.das",
  "output_sha256": "SHA256",
  "binding_valid": true
}
```

Record the full content URL locally when needed, while reports intended for publication may retain only origin and digest. Revalidate package magic, declared size, redirects, and final binding on every install.

## 5. Open questions

- Current production response types for valid, expired, and mistyped share codes.
- Whether HTTPS is available for the MaiyaFunc operation used by Android 1.2.7.
- Authentication, throttling, locale, and device-model checks applied by the service.
- Whether server `number`, `newext`, and `cover` should be honored or presented only as candidates for local slot allocation.
- Resume behavior and hash metadata for large DAB downloads.

Capture live responses as fixtures before implementing parsers. Keep network resolution tests separate from deterministic binder and installer tests.
