package dev.latent.guest.facilities;

/** Expand the unsigned bytes used by the legacy String constructors into UTF-16. */
public final class HighByteCharacters {
    private HighByteCharacters() {}

    public static char[] decode(byte[] input, int highByte) {
        return decode(input, highByte, 0, input.length);
    }

    public static char[] decode(byte[] input, int highByte, int offset, int count) {
        int length = input.length;
        if (offset < 0 || count < 0 || offset > length - count) {
            throw new StringIndexOutOfBoundsException();
        }
        var result = new char[count];
        for (int i = 0; i < count; i++) {
            result[i] = (char) ((highByte << 8) | (input[offset + i] & 0xff));
        }
        return result;
    }
}
