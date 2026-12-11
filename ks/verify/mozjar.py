"""Open a Firefox omni.ja with Python's zipfile, whether it is a plain zip or Mozilla's "optimized" jar.

MOZILLA_OFFICIAL builds (Camoufox v159+; v156 still wrote plain zips) package omni.ja in Mozilla's optimized layout
(python/mozbuild/mozpack/mozjar.py, JarWriter(optimize=True)): a 4-byte little-endian read-ahead length, then the
central directory, then the local entries, then the end-of-central-directory record whose cd_offset is 4.
zipfile assumes the central directory sits right before the EOCD and fails ("Bad magic number for central
directory"). The local-header offsets in the central directory are absolute file offsets either way, so appending
a copy of the central directory after the entries, with an EOCD pointing at it, gives a plain zip with the same
entries and bytes; no entry data is moved."""
import io, struct, zipfile

EOCD = b'PK\x05\x06'


def open_jar(path):
    data = open(path, 'rb').read()
    if data[:4] == b'PK\x03\x04' or data[4:8] != b'PK\x01\x02':
        return zipfile.ZipFile(io.BytesIO(data))           # plain zip (or not a jar: let zipfile raise)
    e = data.rfind(EOCD, max(0, len(data) - 65557))
    if e < 0:
        raise zipfile.BadZipFile(f'{path}: optimized jar without an end-of-central-directory record')
    (_, disk, cd_disk, n_disk, n_total, cd_size, cd_off, clen) = struct.unpack('<4sHHHHIIH', data[e:e + 22])
    if cd_off != 4 or 8 + cd_size > e:
        raise zipfile.BadZipFile(f'{path}: unexpected optimized-jar layout (cd_offset={cd_off}, cd_size={cd_size})')
    cd = data[cd_off:cd_off + cd_size]
    eocd = struct.pack('<4sHHHHIIH', EOCD, disk, cd_disk, n_disk, n_total, cd_size, e, 0)
    return zipfile.ZipFile(io.BytesIO(data[:e] + cd + eocd))


if __name__ == '__main__':
    import sys
    z = open_jar(sys.argv[1]); print(f'{sys.argv[1]}: {len(z.infolist())} entries'); z.testzip()
