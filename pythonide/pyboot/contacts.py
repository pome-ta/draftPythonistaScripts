#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
contacts - Pythonista-compatible contacts module with modern iOS extensions.

This module preserves the classic Person/Group/save/revert workflow while
exposing modern Contacts / ContactsUI features such as pickers, system contact
cards, vCard import/export, containers, and change history.
"""

from __future__ import annotations

import base64
import copy
import ctypes
import json
import weakref

from miniapp_security import require_file_path

__all__ = [
    'PERSON', 'ORGANIZATION',
    'ContactsError', 'Person', 'Group', 'Container', 'PropertySelection',
    'authorization_status', 'capabilities', 'is_authorized', 'request_access',
    'get_all_people', 'get_person', 'get_me', 'find', 'find_by_phone', 'find_by_email',
    'add_person', 'remove_person', 'save', 'revert',
    'get_all_groups', 'get_group', 'add_group', 'remove_group',
    'get_all_containers', 'get_default_container', 'get_people_in_group',
    'get_people_in_container', 'get_groups_in_container',
    'pick_contact', 'pick_contacts', 'pick_property',
    'show_person', 'edit_person', 'new_person',
    'export_vcards', 'import_vcards', 'get_change_history',
    'manage_limited_access', 'localized_label',
]

PERSON = 0
ORGANIZATION = 1

_UNSET = object()
_lib = None

_people_by_identifier = weakref.WeakValueDictionary()
_groups_by_identifier = weakref.WeakValueDictionary()
_containers_by_identifier = weakref.WeakValueDictionary()

_tracked_people = weakref.WeakSet()
_tracked_groups = weakref.WeakSet()

_pending_new_people = []
_pending_deleted_people = []
_pending_new_groups = []
_pending_deleted_groups = []
_pending_membership_add = []
_pending_membership_remove = []


def _pair_matches(item, left, right):
    return item[0] is left and item[1] is right


def _append_unique_pair(bucket, left, right):
    if not any(_pair_matches(item, left, right) for item in bucket):
        bucket.append((left, right))


def _remove_identity_pair(bucket, left, right):
    bucket[:] = [item for item in bucket if not _pair_matches(item, left, right)]


def _drop_pairs_with_record(bucket, record):
    bucket[:] = [item for item in bucket if item[0] is not record and item[1] is not record]


class ContactsError(RuntimeError):
    def __init__(self, message, code=None, domain=None):
        super().__init__(message)
        self.code = code
        self.domain = domain


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        _lib.contacts_invoke_json.restype = ctypes.c_void_p
        _lib.contacts_invoke_json.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.contacts_free_string.restype = None
        _lib.contacts_free_string.argtypes = [ctypes.c_void_p]
    except Exception:
        _lib = False
    return _lib


def _invoke(command, payload=None):
    lib = _init_lib()
    if not lib or lib is False:
        raise ContactsError('Native contacts bridge is unavailable.')

    if payload is None:
        payload_bytes = None
    else:
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')

    ptr = lib.contacts_invoke_json(command.encode('utf-8'), payload_bytes)
    if not ptr:
        raise ContactsError('Native contacts bridge returned no response.')

    try:
        text = ctypes.string_at(ptr).decode('utf-8')
    finally:
        lib.contacts_free_string(ptr)

    if not text:
        raise ContactsError('Native contacts bridge returned an empty response.')

    response = json.loads(text)
    if response.get('ok'):
        return response.get('result')
    raise ContactsError(
        response.get('error') or 'Contacts operation failed.',
        code=response.get('code'),
        domain=response.get('domain'),
    )


def _deepcopy(value):
    return copy.deepcopy(value)


def _decode_base64(value):
    if not value or value is None:
        return None
    if isinstance(value, bytes):
        return value
    return base64.b64decode(value)


def _encode_base64(value):
    if value is None:
        return None
    if isinstance(value, bytearray):
        value = bytes(value)
    if not isinstance(value, (bytes, bytearray)):
        raise TypeError('Expected bytes-like value.')
    return base64.b64encode(value).decode('ascii')


def _record_ref(value):
    identifier = getattr(value, 'identifier', None)
    if identifier:
        return identifier
    record_id = getattr(value, 'id', None)
    if record_id not in (None, -1):
        return record_id
    return value


def _normalize_person_dict(raw):
    data = {
        'id': raw.get('id', -1),
        'identifier': raw.get('identifier'),
        'kind': raw.get('kind', PERSON),
        'contact_type': raw.get('contact_type', 'person'),
        'prefix': raw.get('prefix', ''),
        'first_name': raw.get('first_name', ''),
        'middle_name': raw.get('middle_name', ''),
        'last_name': raw.get('last_name', ''),
        'previous_last_name': raw.get('previous_last_name', ''),
        'suffix': raw.get('suffix', ''),
        'nickname': raw.get('nickname', ''),
        'organization': raw.get('organization', ''),
        'department': raw.get('department', ''),
        'job_title': raw.get('job_title', ''),
        'phonetic_first_name': raw.get('phonetic_first_name', ''),
        'phonetic_middle_name': raw.get('phonetic_middle_name', ''),
        'phonetic_last_name': raw.get('phonetic_last_name', ''),
        'phonetic_organization': raw.get('phonetic_organization', ''),
        'full_name': raw.get('full_name', ''),
        'phone': _deepcopy(raw.get('phone', [])),
        'email': _deepcopy(raw.get('email', [])),
        'address': _deepcopy(raw.get('address', [])),
        'url': _deepcopy(raw.get('url', [])),
        'related_names': _deepcopy(raw.get('related_names', [])),
        'social_profile': _deepcopy(raw.get('social_profile', [])),
        'instant_message': _deepcopy(raw.get('instant_message', [])),
        'birthday': _deepcopy(raw.get('birthday')),
        'non_gregorian_birthday': _deepcopy(raw.get('non_gregorian_birthday')),
        'dates': _deepcopy(raw.get('dates', [])),
        'note': raw.get('note'),
        'has_image': bool(raw.get('has_image', False)),
        'image_data_available': bool(raw.get('image_data_available', False)),
        'creation_date': raw.get('creation_date'),
        'modification_date': raw.get('modification_date'),
    }
    if not data['full_name']:
        data['full_name'] = ' '.join(
            part for part in [data['first_name'], data['middle_name'], data['last_name']] if part
        ).strip()
    return data


def _normalize_group_dict(raw):
    return {
        'id': raw.get('id', -1),
        'identifier': raw.get('identifier'),
        'name': raw.get('name', ''),
        'container_identifier': raw.get('container_identifier'),
    }


def _normalize_container_dict(raw):
    return {
        'identifier': raw.get('identifier'),
        'name': raw.get('name', ''),
        'type': raw.get('type', 'unassigned'),
        'is_default': bool(raw.get('is_default', False)),
    }


def _person_payload_from_state(data):
    return {
        'kind': data.get('kind', PERSON),
        'contact_type': data.get('contact_type', 'person'),
        'prefix': data.get('prefix', ''),
        'first_name': data.get('first_name', ''),
        'middle_name': data.get('middle_name', ''),
        'last_name': data.get('last_name', ''),
        'previous_last_name': data.get('previous_last_name', ''),
        'suffix': data.get('suffix', ''),
        'nickname': data.get('nickname', ''),
        'organization': data.get('organization', ''),
        'department': data.get('department', ''),
        'job_title': data.get('job_title', ''),
        'phonetic_first_name': data.get('phonetic_first_name', ''),
        'phonetic_middle_name': data.get('phonetic_middle_name', ''),
        'phonetic_last_name': data.get('phonetic_last_name', ''),
        'phonetic_organization': data.get('phonetic_organization', ''),
        'phone': _deepcopy(data.get('phone', [])),
        'email': _deepcopy(data.get('email', [])),
        'address': _deepcopy(data.get('address', [])),
        'url': _deepcopy(data.get('url', [])),
        'related_names': _deepcopy(data.get('related_names', [])),
        'social_profile': _deepcopy(data.get('social_profile', [])),
        'instant_message': _deepcopy(data.get('instant_message', [])),
        'birthday': _deepcopy(data.get('birthday')),
        'non_gregorian_birthday': _deepcopy(data.get('non_gregorian_birthday')),
        'dates': _deepcopy(data.get('dates', [])),
        'note': data.get('note'),
    }


class Person:
    _internal_attrs = {
        '_data', '_original_data', '_image_data_cache', '_thumbnail_image_data_cache',
        '_vcard_cache', '_deleted', '_is_new', '_dirty_image_explicit',
    }

    def __init__(self, data=None, is_new=False):
        object.__setattr__(self, '_data', _normalize_person_dict(data or {}))
        object.__setattr__(self, '_original_data', _deepcopy(_normalize_person_dict(data or {})))
        object.__setattr__(self, '_image_data_cache', _UNSET)
        object.__setattr__(self, '_thumbnail_image_data_cache', _UNSET)
        object.__setattr__(self, '_vcard_cache', _UNSET)
        object.__setattr__(self, '_deleted', False)
        object.__setattr__(self, '_is_new', is_new or not self._data.get('identifier'))
        object.__setattr__(self, '_dirty_image_explicit', False)
        _tracked_people.add(self)

    def __repr__(self):
        label = self.full_name or self.organization or '(unnamed contact)'
        return f'<Person {label!r}>'

    def __getattr__(self, name):
        if name in self._data:
            return self._data[name]
        raise AttributeError(name)

    def __setattr__(self, name, value):
        if name in self._internal_attrs or name in ('image_data', 'thumbnail_image_data', 'vcard'):
            object.__setattr__(self, name, value)
            return
        self._data[name] = value

    @property
    def id(self):
        return self._data.get('id', -1)

    @property
    def identifier(self):
        return self._data.get('identifier')

    @property
    def deleted(self):
        return self._deleted

    @property
    def image_data(self):
        if self._image_data_cache is _UNSET and self.identifier:
            result = _invoke('get_person_image_data', {
                'identifier': self.identifier,
                'thumbnail': False,
            })
            self._image_data_cache = _decode_base64(result.get('data_base64')) if result else None
        return None if self._image_data_cache is _UNSET else self._image_data_cache

    @image_data.setter
    def image_data(self, value):
        if value is None:
            object.__setattr__(self, '_image_data_cache', None)
        elif isinstance(value, bytearray):
            object.__setattr__(self, '_image_data_cache', bytes(value))
        elif isinstance(value, bytes):
            object.__setattr__(self, '_image_data_cache', value)
        else:
            raise TypeError('image_data must be bytes-like or None')
        object.__setattr__(self, '_dirty_image_explicit', True)
        self._data['has_image'] = self._image_data_cache is not None
        self._data['image_data_available'] = self._image_data_cache is not None

    @property
    def thumbnail_image_data(self):
        if self._thumbnail_image_data_cache is _UNSET and self.identifier:
            result = _invoke('get_person_image_data', {
                'identifier': self.identifier,
                'thumbnail': True,
            })
            self._thumbnail_image_data_cache = _decode_base64(result.get('data_base64')) if result else None
        return None if self._thumbnail_image_data_cache is _UNSET else self._thumbnail_image_data_cache

    @property
    def vcard(self):
        if self._vcard_cache is _UNSET and self.identifier:
            result = _invoke('get_person_vcard', {
                'identifier': self.identifier,
            })
            self._vcard_cache = _decode_base64(result.get('data_base64')) if result else None
        return None if self._vcard_cache is _UNSET else self._vcard_cache

    def _replace_from_native(self, raw):
        normalized = _normalize_person_dict(raw)
        object.__setattr__(self, '_data', normalized)
        object.__setattr__(self, '_original_data', _deepcopy(normalized))
        object.__setattr__(self, '_deleted', False)
        object.__setattr__(self, '_is_new', False)
        object.__setattr__(self, '_dirty_image_explicit', False)
        if raw.get('image_data_base64') is not None:
            object.__setattr__(self, '_image_data_cache', _decode_base64(raw.get('image_data_base64')))
        else:
            object.__setattr__(self, '_image_data_cache', _UNSET)
        if raw.get('thumbnail_image_data_base64') is not None:
            object.__setattr__(self, '_thumbnail_image_data_cache', _decode_base64(raw.get('thumbnail_image_data_base64')))
        else:
            object.__setattr__(self, '_thumbnail_image_data_cache', _UNSET)
        if raw.get('vcard_base64') is not None:
            object.__setattr__(self, '_vcard_cache', _decode_base64(raw.get('vcard_base64')))
        else:
            object.__setattr__(self, '_vcard_cache', _UNSET)

    def _serialize_for_native(self):
        payload = _person_payload_from_state(self._data)
        if self._dirty_image_explicit:
            if self._image_data_cache is None:
                payload['image_data'] = None
            else:
                payload['image_data_base64'] = _encode_base64(self._image_data_cache)
        return payload

    def _is_dirty(self):
        return self._serialize_for_native() != _person_payload_from_state(self._original_data)


class Group:
    _internal_attrs = {'_data', '_original_data', '_deleted', '_is_new'}

    def __init__(self, name=None, data=None, is_new=False):
        raw = _normalize_group_dict(data or {})
        if name is not None:
            raw['name'] = name
        object.__setattr__(self, '_data', raw)
        object.__setattr__(self, '_original_data', _deepcopy(raw))
        object.__setattr__(self, '_deleted', False)
        object.__setattr__(self, '_is_new', is_new or not raw.get('identifier'))
        _tracked_groups.add(self)

    def __repr__(self):
        return f'<Group {self.name!r}>'

    def __getattr__(self, name):
        if name in self._data:
            return self._data[name]
        raise AttributeError(name)

    def __setattr__(self, name, value):
        if name in self._internal_attrs:
            object.__setattr__(self, name, value)
            return
        self._data[name] = value

    @property
    def id(self):
        return self._data.get('id', -1)

    @property
    def identifier(self):
        return self._data.get('identifier')

    def _replace_from_native(self, raw):
        normalized = _normalize_group_dict(raw)
        object.__setattr__(self, '_data', normalized)
        object.__setattr__(self, '_original_data', _deepcopy(normalized))
        object.__setattr__(self, '_deleted', False)
        object.__setattr__(self, '_is_new', False)

    def _serialize_for_native(self):
        payload = {'name': self.name}
        if self._data.get('container_identifier'):
            payload['container_identifier'] = self._data.get('container_identifier')
        return payload

    def _is_dirty(self):
        return self._serialize_for_native() != {'name': self._original_data.get('name', '')}

    def members(self):
        return get_people_in_group(self)

    def add_member(self, person):
        if not isinstance(person, Person):
            raise TypeError('add_member expects a Person')
        if not self.identifier:
            add_group(self)
        if not person.identifier:
            add_person(person)
        _append_unique_pair(_pending_membership_add, self, person)
        _remove_identity_pair(_pending_membership_remove, self, person)

    def remove_member(self, person):
        if not isinstance(person, Person):
            raise TypeError('remove_member expects a Person')
        if any(_pair_matches(item, self, person) for item in _pending_membership_add):
            _remove_identity_pair(_pending_membership_add, self, person)
            return
        if not self.identifier or not person.identifier:
            return
        _append_unique_pair(_pending_membership_remove, self, person)


class Container:
    def __init__(self, data):
        self._data = _normalize_container_dict(data)

    def __repr__(self):
        return f'<Container {self.name!r}>'

    def __getattr__(self, name):
        if name in self._data:
            return self._data[name]
        raise AttributeError(name)

    def people(self):
        return get_people_in_container(self)

    def groups(self):
        return get_groups_in_container(self)


class PropertySelection:
    def __init__(self, data):
        self.contact = _person_from_native(data.get('contact')) if data.get('contact') else None
        self.contact_identifier = data.get('contact_identifier')
        self.property_identifier = data.get('property_identifier')
        self.key = data.get('key')
        self.label = data.get('label')
        self.localized_label = data.get('localized_label', '')
        self.value = data.get('value')

    def __repr__(self):
        return f'<PropertySelection {self.key!r} {self.value!r}>'


def _person_from_native(raw):
    if raw is None:
        return None
    identifier = raw.get('identifier')
    if identifier and identifier in _people_by_identifier:
        person = _people_by_identifier[identifier]
        person._replace_from_native(raw)
        return person
    person = Person(raw, is_new=False)
    if identifier:
        _people_by_identifier[identifier] = person
    return person


def _group_from_native(raw):
    if raw is None:
        return None
    identifier = raw.get('identifier')
    if identifier and identifier in _groups_by_identifier:
        group = _groups_by_identifier[identifier]
        group._replace_from_native(raw)
        return group
    group = Group(data=raw, is_new=False)
    if identifier:
        _groups_by_identifier[identifier] = group
    return group


def _container_from_native(raw):
    if raw is None:
        return None
    identifier = raw.get('identifier')
    if identifier and identifier in _containers_by_identifier:
        container = _containers_by_identifier[identifier]
        container._data = _normalize_container_dict(raw)
        return container
    container = Container(raw)
    if identifier:
        _containers_by_identifier[identifier] = container
    return container


def authorization_status():
    return _invoke('authorization_status')


def capabilities():
    return _invoke('capabilities')


def is_authorized():
    return bool(_invoke('is_authorized'))


def request_access():
    result = _invoke('request_access')
    return bool(result.get('granted'))


def localized_label(label):
    return _invoke('localized_label', {'label': label})


def get_all_people(limit=0, offset=0, container=None):
    result = _invoke('get_all_people', {
        'limit': int(limit or 0),
        'offset': int(offset or 0),
        'container_identifier': getattr(container, 'identifier', container),
    })
    return [_person_from_native(item) for item in (result or [])]


def get_person(person_or_id, include_image_data=False, include_vcard=False):
    result = _invoke('get_person', {
        'identifier': _record_ref(person_or_id),
        'include_image_data': bool(include_image_data),
        'include_vcard': bool(include_vcard),
    })
    if not result or result is None:
        return None
    return _person_from_native(result)


def get_me():
    result = _invoke('get_me')
    if not result or result is None:
        return None
    return _person_from_native(result)


def find(name):
    result = _invoke('find', {'name': name}) or []
    people = [_person_from_native(item) for item in result]
    query = (name or '').strip().lower()
    if not query:
        return people
    prefix_matches = []
    for person in people:
        haystacks = [
            person.full_name or '',
            person.first_name or '',
            person.last_name or '',
            person.organization or '',
        ]
        if any(text.lower().startswith(query) for text in haystacks if text):
            prefix_matches.append(person)
    return prefix_matches or people


def find_by_phone(phone):
    result = _invoke('find_by_phone', {'phone': phone}) or []
    return [_person_from_native(item) for item in result]


def find_by_email(email):
    result = _invoke('find_by_email', {'email': email}) or []
    return [_person_from_native(item) for item in result]


def add_person(person=None):
    if person is None:
        person = Person(is_new=True)
    elif not isinstance(person, Person):
        raise TypeError('add_person expects a Person or None')
    if person.identifier:
        return person
    _pending_deleted_people[:] = [item for item in _pending_deleted_people if item is not person]
    if person not in _pending_new_people:
        _pending_new_people.append(person)
    person._deleted = False
    person._is_new = True
    return person


def remove_person(person):
    if not isinstance(person, Person):
        raise TypeError('remove_person expects a Person')
    if person in _pending_new_people:
        _pending_new_people[:] = [item for item in _pending_new_people if item is not person]
        _drop_pairs_with_record(_pending_membership_add, person)
        _drop_pairs_with_record(_pending_membership_remove, person)
        person._deleted = True
        return
    if person not in _pending_deleted_people:
        _pending_deleted_people.append(person)
    _drop_pairs_with_record(_pending_membership_add, person)
    _drop_pairs_with_record(_pending_membership_remove, person)
    person._deleted = True


def get_all_groups(container=None):
    result = _invoke('get_all_groups', {
        'container_identifier': getattr(container, 'identifier', container),
    }) or []
    return [_group_from_native(item) for item in result]


def get_group(group_or_id):
    result = _invoke('get_group', {'identifier': _record_ref(group_or_id)})
    if not result or result is None:
        return None
    return _group_from_native(result)


def add_group(group=None):
    if group is None:
        group = Group(is_new=True)
    elif isinstance(group, str):
        group = Group(name=group, is_new=True)
    elif not isinstance(group, Group):
        raise TypeError('add_group expects a Group, a name string, or None')
    if group.identifier:
        return group
    _pending_deleted_groups[:] = [item for item in _pending_deleted_groups if item is not group]
    if group not in _pending_new_groups:
        _pending_new_groups.append(group)
    group._deleted = False
    group._is_new = True
    return group


def remove_group(group):
    if not isinstance(group, Group):
        raise TypeError('remove_group expects a Group')
    if group in _pending_new_groups:
        _pending_new_groups[:] = [item for item in _pending_new_groups if item is not group]
        _drop_pairs_with_record(_pending_membership_add, group)
        _drop_pairs_with_record(_pending_membership_remove, group)
        group._deleted = True
        return
    if group not in _pending_deleted_groups:
        _pending_deleted_groups.append(group)
    _drop_pairs_with_record(_pending_membership_add, group)
    _drop_pairs_with_record(_pending_membership_remove, group)
    group._deleted = True


def get_all_containers():
    result = _invoke('get_all_containers') or []
    return [_container_from_native(item) for item in result]


def get_default_container():
    result = _invoke('get_default_container')
    if not result or result is None:
        return None
    return _container_from_native(result)


def get_people_in_group(group):
    result = _invoke('get_people_in_group', {'identifier': _record_ref(group)}) or []
    return [_person_from_native(item) for item in result]


def get_people_in_container(container):
    result = _invoke('get_people_in_container', {'identifier': _record_ref(container)}) or []
    return [_person_from_native(item) for item in result]


def get_groups_in_container(container):
    result = _invoke('get_groups_in_container', {'identifier': _record_ref(container)}) or []
    return [_group_from_native(item) for item in result]


def pick_contact(multi=False):
    result = _invoke('pick_contact', {'multi': bool(multi)})
    if not result or result is None:
        return [] if multi else None
    if multi:
        return [_person_from_native(item) for item in result]
    return _person_from_native(result)


def pick_contacts():
    return pick_contact(multi=True)


def pick_property(kind='phone', multi=False):
    result = _invoke('pick_property', {
        'kind': kind,
        'multi': bool(multi),
    })
    if not result or result is None:
        return [] if multi else None
    if multi:
        return [PropertySelection(item) for item in result]
    return PropertySelection(result)


def show_person(person, *, allows_editing=True, allows_actions=True,
                displayed_property_keys=None, property_key=None,
                property_identifier=None, should_show_linked_contacts=False):
    if isinstance(person, Person) and not person.identifier:
        return new_person(seed=person)
    result = _invoke('show_person', {
        'identifier': _record_ref(person),
        'allows_editing': bool(allows_editing),
        'allows_actions': bool(allows_actions),
        'displayed_property_keys': displayed_property_keys,
        'property_key': property_key,
        'property_identifier': property_identifier,
        'should_show_linked_contacts': bool(should_show_linked_contacts),
    })
    if not result or result is None:
        return None
    return _person_from_native(result)


def edit_person(person, **kwargs):
    if isinstance(person, Person) and not person.identifier:
        return new_person(seed=person)
    result = _invoke('edit_person', {
        'identifier': _record_ref(person),
        'allows_actions': bool(kwargs.get('allows_actions', True)),
        'displayed_property_keys': kwargs.get('displayed_property_keys'),
        'should_show_linked_contacts': bool(kwargs.get('should_show_linked_contacts', False)),
    })
    if not result or result is None:
        return None
    return _person_from_native(result)


def new_person(seed=None, container=None, group=None):
    if isinstance(seed, Person):
        seed_payload = seed._serialize_for_native()
    elif isinstance(seed, dict):
        seed_payload = _deepcopy(seed)
    elif seed is None:
        seed_payload = None
    else:
        raise TypeError('seed must be a Person, dict, or None')

    result = _invoke('new_person', {
        'seed': seed_payload,
        'container_identifier': getattr(container, 'identifier', container),
        'group_identifier': getattr(group, 'identifier', group),
    })
    if not result or result is None:
        return None
    return _person_from_native(result)


def export_vcards(people):
    refs = [_record_ref(person) for person in people]
    result = _invoke('export_vcards', {'people': refs})
    return _decode_base64(result.get('data_base64')) if result else None


def import_vcards(data, container=None):
    payload = {
        'container_identifier': getattr(container, 'identifier', container),
    }
    if isinstance(data, str):
        payload['path'] = require_file_path(
            data,
            operation='read vCard import',
        )
    elif isinstance(data, bytearray):
        payload['data_base64'] = _encode_base64(bytes(data))
    elif isinstance(data, bytes):
        payload['data_base64'] = _encode_base64(data)
    else:
        raise TypeError('import_vcards expects bytes-like data or a filesystem path string')
    result = _invoke('import_vcards', payload) or {}
    return [_person_from_native(item) for item in result.get('people', [])]


def get_change_history(token=None, include_group_changes=True, excluded_transaction_authors=None):
    payload = {
        'include_group_changes': bool(include_group_changes),
    }
    if token is not None:
        if isinstance(token, str):
            payload['token_base64'] = token
        else:
            payload['token_base64'] = _encode_base64(token)
    if excluded_transaction_authors:
        payload['excluded_transaction_authors'] = list(excluded_transaction_authors)
    result = _invoke('get_change_history', payload) or {}
    next_token = result.get('token_base64')
    return {
        'events': result.get('events', []),
        'token': _decode_base64(next_token) if next_token else None,
    }


def manage_limited_access():
    result = _invoke('manage_limited_access') or {}
    return result.get('selected_identifiers', [])


def _clear_pending_state():
    _pending_new_people.clear()
    _pending_deleted_people.clear()
    _pending_new_groups.clear()
    _pending_deleted_groups.clear()
    _pending_membership_add.clear()
    _pending_membership_remove.clear()


def save():
    new_people = [person for person in _pending_new_people if not person._deleted]
    new_groups = [group for group in _pending_new_groups if not group._deleted]

    person_client_keys = {
        id(person): f'pending-person-{index}'
        for index, person in enumerate(new_people)
    }
    group_client_keys = {
        id(group): f'pending-group-{index}'
        for index, group in enumerate(new_groups)
    }

    people_add = [
        {
            'client_key': person_client_keys[id(person)],
            'data': person._serialize_for_native(),
        }
        for person in new_people
    ]
    people_update = [
        {'identifier': person.identifier, 'data': person._serialize_for_native()}
        for person in list(_tracked_people)
        if person.identifier and not person._deleted and person._is_dirty() and person not in _pending_new_people
    ]
    people_delete = [
        {'identifier': person.identifier}
        for person in _pending_deleted_people
        if person.identifier
    ]

    groups_add = []
    for group in new_groups:
        payload = group._serialize_for_native()
        payload['client_key'] = group_client_keys[id(group)]
        groups_add.append(payload)
    groups_update = [
        {'identifier': group.identifier, 'name': group.name}
        for group in list(_tracked_groups)
        if group.identifier and not group._deleted and group._is_dirty() and group not in _pending_new_groups
    ]
    groups_delete = [
        {'identifier': group.identifier}
        for group in _pending_deleted_groups
        if group.identifier
    ]

    membership_add = []
    for group, person in _pending_membership_add:
        if not isinstance(group, Group) or not isinstance(person, Person):
            continue
        payload = {}
        if group.identifier:
            payload['group_identifier'] = group.identifier
        elif id(group) in group_client_keys:
            payload['group_client_key'] = group_client_keys[id(group)]
        else:
            continue
        if person.identifier:
            payload['person_identifier'] = person.identifier
        elif id(person) in person_client_keys:
            payload['person_client_key'] = person_client_keys[id(person)]
        else:
            continue
        membership_add.append(payload)

    membership_remove = []
    for group, person in _pending_membership_remove:
        if not isinstance(group, Group) or not isinstance(person, Person):
            continue
        payload = {}
        if group.identifier:
            payload['group_identifier'] = group.identifier
        elif id(group) in group_client_keys:
            payload['group_client_key'] = group_client_keys[id(group)]
        else:
            continue
        if person.identifier:
            payload['person_identifier'] = person.identifier
        elif id(person) in person_client_keys:
            payload['person_client_key'] = person_client_keys[id(person)]
        else:
            continue
        membership_remove.append(payload)

    if not any([people_add, people_update, people_delete, groups_add, groups_update, groups_delete, membership_add, membership_remove]):
        return False

    result = _invoke('apply_changes', {
        'people': {
            'add': people_add,
            'update': people_update,
            'delete': people_delete,
        },
        'groups': {
            'add': groups_add,
            'update': groups_update,
            'delete': groups_delete,
        },
        'memberships': {
            'add': membership_add,
            'remove': membership_remove,
        },
    }) or {}

    added_people = list(result.get('people_added', []))
    added_people_by_client_key = {
        raw.get('client_key'): raw for raw in added_people
        if raw.get('client_key')
    }
    fallback_people = [raw for raw in added_people if not raw.get('client_key')]
    for person in new_people:
        raw = added_people_by_client_key.get(person_client_keys[id(person)])
        if raw is None and fallback_people:
            raw = fallback_people.pop(0)
        if raw is None:
            continue
        person._replace_from_native(raw)
        if person.identifier:
            _people_by_identifier[person.identifier] = person

    updated_people = {raw.get('identifier'): raw for raw in result.get('people_updated', [])}
    for person in list(_tracked_people):
        if person.identifier in updated_people:
            person._replace_from_native(updated_people[person.identifier])

    for person in _pending_deleted_people:
        person._deleted = True

    added_groups = list(result.get('groups_added', []))
    added_groups_by_client_key = {
        raw.get('client_key'): raw for raw in added_groups
        if raw.get('client_key')
    }
    fallback_groups = [raw for raw in added_groups if not raw.get('client_key')]
    for group in new_groups:
        raw = added_groups_by_client_key.get(group_client_keys[id(group)])
        if raw is None and fallback_groups:
            raw = fallback_groups.pop(0)
        if raw is None:
            continue
        group._replace_from_native(raw)
        if group.identifier:
            _groups_by_identifier[group.identifier] = group

    updated_groups = {raw.get('identifier'): raw for raw in result.get('groups_updated', [])}
    for group in list(_tracked_groups):
        if group.identifier in updated_groups:
            group._replace_from_native(updated_groups[group.identifier])

    for group in _pending_deleted_groups:
        group._deleted = True

    _clear_pending_state()
    return True


def revert():
    for person in list(_tracked_people):
        person._data = _deepcopy(person._original_data)
        person._deleted = False
        person._is_new = not bool(person.identifier)
        person._image_data_cache = _UNSET
        person._thumbnail_image_data_cache = _UNSET
        person._vcard_cache = _UNSET
        person._dirty_image_explicit = False
    for group in list(_tracked_groups):
        group._data = _deepcopy(group._original_data)
        group._deleted = False
        group._is_new = not bool(group.identifier)
    _clear_pending_state()
