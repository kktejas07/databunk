import { View } from 'react-native';
import { Me } from '../api';
import { Route } from '../router';
import { allowed, roleName } from '../Shell';
import { Body, Button, Card, H1, H2, useWide } from '../ui';

const CAN: Record<Me['role'], string> = {
  owner: 'You can do everything, including making other people admins.',
  admin: 'You can connect accounts, move files and manage people.',
  operator: 'You can check and move files between the accounts your admins connected.',
  user: 'You can check and move files between the accounts your admins connected.',
  auditor: 'You can read every move and its report. You cannot change anything.',
};

export function AccountScreen({ me, go, onSignOut }: { me: Me; go: (r: Route) => void; onSignOut: () => void }) {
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
      <Button kind="secondary" label="Sign out" onPress={onSignOut} />
    </View>
  );
}
