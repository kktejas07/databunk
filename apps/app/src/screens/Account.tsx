import { View } from 'react-native';
import { Me } from '../api';
import { Route } from '../router';
import { allowed, roleName } from '../Shell';
import { Body, Button, Card, Confirm, H1, H2, useWide } from '../ui';

const CAN: Record<Me['role'], string> = {
  owner: 'You can do everything, including making other people admins.',
  admin: 'You can connect accounts, move files and manage people.',
  operator: 'You can check and move files between the accounts your admins connected.',
  user: 'You can check and move files between the accounts your admins connected.',
  auditor: 'You can read every move and its report. You cannot change anything.',
};

export function AccountScreen({ me, uploading, go, onSignOut }: { me: Me; uploading: boolean; go: (r: Route) => void; onSignOut: () => void }) {
  const wide = useWide();
  const can = allowed(me);
  return (
    <View style={{ gap: 16 }}>
      <H1>Your account</H1>
      <Card>
        <H2>{me.name ?? me.email}</H2>
        <Body muted>{me.email} · {roleName(me.role)}</Body>
        <Body>{CAN[me.role]}</Body>
      </Card>
      {!wide && can.includes('team') && <Button kind="secondary" label="Team" onPress={() => go({ name: 'team' })} />}
      {!wide && can.includes('devices') && <Button kind="secondary" label="Devices" onPress={() => go({ name: 'devices' })} />}
      <Button kind="secondary" label="Change password" onPress={() => go({ name: 'password' })} />
      {uploading
        ? <Confirm label="Sign out" question="Files are being uploaded from this device. Signing out stops that, and you would have to pick the files again." yes="Stop and sign out" onYes={onSignOut} />
        : <Button kind="secondary" label="Sign out" onPress={onSignOut} />}
    </View>
  );
}
