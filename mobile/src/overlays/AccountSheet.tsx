import React, { useEffect, useState } from 'react';
import { View } from 'react-native';
import { useAccount } from '../account/account';
import { useStore } from '../store';
import { colors, space } from '../theme';
import { Button } from '../ui/Button';
import { Sheet } from '../ui/Sheet';
import { Spinner } from '../ui/Spinner';
import { T } from '../ui/T';
import { FieldMessage, TextField } from '../ui/TextField';

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/**
 * Signing in and out. An account is only for saved maps, and the sheet says
 * so, because nobody should think they need one to play.
 *
 * In production: an email address, then the code sent to it; or Sign in with
 * Apple on an iPhone. On a development server: one tap, as the call sign.
 */
export function AccountSheet({ onClose }: { onClose: () => void }) {
  const a = useAccount();
  const callSign = useStore((s) => s.name.trim());
  const [email, setEmail] = useState('');
  const [code, setCode] = useState('');
  const [sentTo, setSentTo] = useState<string | null>(null);
  useEffect(() => { void a.init(); }, []);   // eslint-disable-line react-hooks/exhaustive-deps

  const send = async () => { if (await a.sendCode(email)) { setSentTo(email.trim()); setCode(''); } };

  let body: React.ReactNode;
  if (a.status === 'unknown') {
    body = <View style={{ alignItems: 'center', padding: space[5] }}><Spinner size={28} /></View>;
  } else if (a.status === 'offline') {
    body = (
      <>
        <FieldMessage tone="error" text="Could not reach the server, so accounts are not available right now." testID="account-error" />
        <Button label="Try again" icon="retry" onPress={() => { void a.init(); }} testID="account-retry" />
      </>
    );
  } else if (a.status === 'in' && a.user) {
    body = (
      <>
        <View style={{ gap: space[1] }}>
          <T v="overline" c={colors.textSecondary}>Signed in as</T>
          <T v="headingM" testID="account-name">{a.user.name || a.user.email || 'Player'}</T>
          {a.user.email && a.user.name ? <T v="label" c={colors.textSecondary}>{a.user.email}</T> : null}
        </View>
        <T v="body" c={colors.textSecondary}>Your scanned maps are saved to this account.</T>
        <Button label="Sign out" icon="leave" onPress={() => { void a.signOut(); }} testID="sign-out" />
      </>
    );
  } else if (a.mode === 'dev') {
    body = (
      <>
        <T v="body" c={colors.textSecondary}>An account keeps the maps you scan. You do not need one to create or join a mission.</T>
        <Button label={callSign ? `Sign in as ${callSign}` : 'Sign in'} variant="primary" loading={a.busy} disabled={!callSign}
          onPress={() => { void a.signInDev(callSign); }} testID="sign-in-dev"
          accessibilityHint={callSign ? undefined : 'Enter a call sign on the main menu first'} />
        {!callSign ? <T v="caption" c={colors.textSecondary}>Enter a call sign on the main menu first.</T> : null}
        <T v="caption" c={colors.textMuted}>This is a development server: it signs you in by name, with no password.</T>
      </>
    );
  } else {
    body = (
      <>
        <T v="body" c={colors.textSecondary}>An account keeps the maps you scan. You do not need one to create or join a mission.</T>
        {a.appleOffered ? <Button label="Sign in with Apple" variant="primary" loading={a.busy} onPress={() => { void a.signInWithApple(); }} testID="sign-in-apple" /> : null}
        {sentTo == null ? (
          <>
            <TextField label="Email" value={email} onChangeText={(t) => { setEmail(t); a.clearError(); }} placeholder="you@example.com"
              keyboardType="email-address" autoCapitalize="none" autoCorrect={false} returnKeyType="send" onSubmitEditing={send} testID="email" />
            <Button label="Email me a code" variant={a.appleOffered ? 'secondary' : 'primary'} loading={a.busy} disabled={!EMAIL.test(email.trim())} onPress={send} testID="send-code" />
          </>
        ) : (
          <>
            <T v="body">We sent a code to {sentTo}.</T>
            <TextField label="Code" value={code} onChangeText={(t) => { setCode(t.replace(/\D/g, '').slice(0, 8)); a.clearError(); }} mono
              keyboardType="number-pad" returnKeyType="done" autoFocus testID="code-field" />
            <Button label="Sign in" variant="primary" loading={a.busy} disabled={code.length < 6}
              onPress={() => { void a.verifyCode(sentTo, code); }} testID="verify-code" />
            <Button label="Use a different email" variant="tertiary" size="md" onPress={() => { setSentTo(null); a.clearError(); }} testID="change-email" />
          </>
        )}
      </>
    );
  }

  return (
    <Sheet title="Account" onClose={onClose} testID="account">
      {body}
      {a.error && a.status !== 'offline' ? <FieldMessage tone="error" text={a.error} testID="account-error" /> : null}
    </Sheet>
  );
}
