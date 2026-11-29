"""Apply identity and conversation-scope changes as distinct operations."""


def transition_subjects(action, change, subjects, updates, previous_plan, question):
    if action not in {'inherit','rescope','replace','clear'} or not isinstance(change,str) or len(change)>100:
        raise ValueError('Invalid subject transition')
    if not isinstance(updates,list) or len(updates)>4:
        raise ValueError('Invalid scope updates')
    if action=='inherit':
        if previous_plan is None or change or updates:
            raise ValueError('No verified plan to inherit')
        return [subject.as_dict() for subject in previous_plan.subjects]
    if not change.strip() or change.casefold() not in question.casefold():
        raise ValueError('Subject change must be grounded in the current question')
    if action=='rescope':
        if previous_plan is None or not previous_plan.subjects or subjects or not updates:
            raise ValueError('Scope changes need an existing subject')
        output=[subject.as_dict() for subject in previous_plan.subjects]
        seen=set()
        for update in updates:
            if not isinstance(update,dict) or set(update)!={'subject_index','scope','direction'}:
                raise ValueError('Invalid scope update')
            index=update['subject_index']
            if type(index) is not int or not 0<=index<len(output) or index in seen:
                raise ValueError('Scope update needs a unique existing subject')
            scope=output[index]['scope'] if update['scope']=='keep' else update['scope']
            if (scope not in {'author','direct','group'}
                    or (output[index]['scope']=='group') != (scope=='group')):
                raise ValueError('Scope changes cannot turn a named group into a person')
            seen.add(index)
            direction=output[index]['direction'] if update['direction']=='keep' else update['direction']
            output[index].update(scope=scope,direction=direction)
        return output
    if updates or (action=='clear' and subjects) or (action=='replace' and not subjects):
        raise ValueError('Subject transition conflicts with the requested subjects')
    return subjects
