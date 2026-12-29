# Security

**Never share your Discord token.** Anyone who has it can use your account, without your password or 2FA. Nobody from
oncord will ever ask for it.

Leaked it? Change your Discord password right away. That makes the old token useless.

## Found a security problem?

[Open an issue](https://github.com/orqz/oncord/issues/new/choose). Leave out your token, email address and messages,
everyone can read it. oncord hides tokens in oncord.log, but look over the lines before you paste them.

oncord runs a local proxy that sees your Discord traffic, [here's how it works](docs/how-it-works.md). It always checks that
it's really talking to Discord. For that it trusts the public certificate authorities and those
[your system trusts](docs/how-it-works.md#the-connection-to-discord).
