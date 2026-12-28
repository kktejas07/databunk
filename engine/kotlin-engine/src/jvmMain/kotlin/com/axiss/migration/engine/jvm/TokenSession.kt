package com.axiss.migration.engine.jvm

class Tokens(val access: String, val refresh: String)

/**
 * Keeps a sign-in alive during a long transfer. The access token lasts 30 minutes; a refresh token works only once,
 * so the screens and the transfer service must share one instance of this and renew one at a time.
 */
class TokenSession(initial: Tokens, private val renew: (refreshToken: String) -> Tokens) {
    @Volatile private var tokens = initial

    fun access(): String = tokens.access

    /** Call after the server refused [rejected]. Renews once, even if several threads ask, and returns the token to retry with. */
    @Synchronized
    fun renewAfter(rejected: String): String {
        if (tokens.access == rejected) tokens = renew(tokens.refresh)
        return tokens.access
    }
}
