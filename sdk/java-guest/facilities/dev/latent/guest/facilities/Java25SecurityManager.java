package dev.latent.guest.facilities;

/** Bodies from the pinned Java 25 contract for the retired Security Manager API. */
@SuppressWarnings("removal")
final class Java25SecurityManager {
    private Java25SecurityManager() {}

    static SecurityManager getSecurityManager() {
        return null;
    }

    static void setSecurityManager(SecurityManager manager) {
        throw new UnsupportedOperationException("Setting a Security Manager is not supported");
    }

    static void checkSetFactory() {
        throw new SecurityException();
    }

    static void checkPackageAccess(String name) {
        throw new SecurityException();
    }
}
